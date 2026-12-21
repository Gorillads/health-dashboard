import json
import sys
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

import opl_fake
import pytest
from fastapi.testclient import TestClient
from test_metrics_dashboard import TODAY, seed

from healthdash.adapters.hevy.sync import upsert_workout
from healthdash.config import Config, Paths, Profile
from healthdash.metrics import general, strength
from healthdash.metrics.baseline import (
    QUANTILES,
    Baseline,
    BaselineMissing,
    Pool,
    age_group,
    bin_cdf,
    bw_bin,
    default,
)
from healthdash.web.app import create_app

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_baseline


@pytest.fixture(scope="module")
def baseline_data():
    return build_baseline.build(opl_fake.rows(), "2026-12-20")


@pytest.fixture(scope="module")
def base(baseline_data):
    return Baseline(baseline_data)


# ---- baseline table ---------------------------------------------------------------------------
def test_helpers():
    assert bw_bin(82.4) == 80 and bw_bin(82.5) == 82.5 and bw_bin(84.99) == 82.5
    assert age_group(23.5) == "18-23" and age_group(24) == "24-34" and age_group(65) == "60+"
    assert age_group(None) is None and age_group(10) is None
    q = [100 + i for i in range(41)]
    assert bin_cdf(q, 90) == 0 and bin_cdf(q, 150) == 1
    assert bin_cdf(q, 120) == pytest.approx(0.5) and bin_cdf(q, 120.5) == pytest.approx(0.5125)
    assert bin_cdf([50] * 41, 50) == 0.0                # a tie is not "stronger than"


def test_best_per_lifter_rules():
    rows = [
        {"Name": "A", "Sex": "M", "Equipment": "Raw", "BodyweightKg": "80", "Age": "30",
         "Best3SquatKg": "150", "Best3BenchKg": "-100", "Best3DeadliftKg": ""},
        {"Name": "A", "Sex": "M", "Equipment": "Raw", "BodyweightKg": "83", "Age": "31",
         "Best3SquatKg": "160", "Best3BenchKg": "100", "Best3DeadliftKg": "200"},
        {"Name": "A", "Sex": "M", "Equipment": "Single-ply", "BodyweightKg": "83",
         "Best3SquatKg": "220"},                         # equipped: ignored
        {"Name": "B", "Sex": "Mx", "Equipment": "Raw", "BodyweightKg": "70",
         "Best3SquatKg": "100"},                         # only M and F
        {"Name": "C", "Sex": "F", "Equipment": "Raw", "BodyweightKg": "",
         "Best3SquatKg": "100"},                         # no bodyweight
    ]
    best = build_baseline.best_per_lifter(rows)
    assert best["squat"] == {("A", "M"): (160.0, 83.0, 31.0)}
    assert best["bench"] == {("A", "M"): (100.0, 83.0, 31.0)}     # failed bench left out
    assert build_baseline.quantiles([1, 2, 3, 4, 5])[20] == 3 and len(QUANTILES) == 41


def test_built_file_shape(baseline_data, tmp_path):
    d = baseline_data
    assert d["source"] == "OpenPowerlifting" and d["data_date"] == "2026-12-20"
    cell = next(iter(next(iter(d["groups"].values())).values()))
    assert len(cell["q"]) == 41 and cell["q"] == sorted(cell["q"])
    raw = {(r["Name"], r["Sex"]) for r in opl_fake.rows() if r["Equipment"] == "Raw"}
    assert d["lifters"]["bench"] == len(raw)            # each lifter counted once
    p = tmp_path / "b.json"
    p.write_text(json.dumps(d))
    assert Baseline.load(p).about()["lifters"] == d["lifters"]
    with pytest.raises(BaselineMissing):
        Baseline.load(tmp_path / "missing.json")


def test_shipped_table_loads():
    about = default().about()
    assert about["source"] == "OpenPowerlifting" and about["license"] == "Public domain"
    assert min(about["lifters"].values()) > 100_000


def test_pool_widens_and_falls_back(base):
    p = base.pool("squat", "M", "24-34", 85)
    assert p.n >= 300 and p.age == "24-34" and p.bw_lo < 85 < p.bw_hi
    assert base.pool("deadlift", "F", "14-17", 60).age == "all"
    assert base.pool("squat", "M", "all", 240) is None


def test_compare_monotonic(base):
    r = base.compare("bench", "M", "all", 85, 125)
    assert 30 < r["percentile"] < 70
    assert base.compare("bench", "M", "all", 85, 90)["percentile"] < r["percentile"]
    assert base.compare("bench", "M", "all", 85, 999)["percentile"] == 100
    assert len(r["curve"]) == 99 and all(a[1] <= b[1] for a, b in pairwise(r["curve"]))
    assert base.compare("bench", "F", "all", 85, 125)["percentile"] > r["percentile"]


def test_pool_mixture_cdf():
    a = {"n": 100, "q": [float(x) for x in range(41)]}
    b = {"n": 300, "q": [float(x) for x in range(40, 81)]}
    p = Pool("M", "all", 0, 1, [a, b])
    assert p.cdf(40) == pytest.approx(0.25)
    assert p.quantile(0.25) == pytest.approx(40, abs=0.01)


# ---- the Strength tab -------------------------------------------------------------------------
def seed_more(conn):
    """seed() gives 6 squat sessions and a weight trend around 88-89 kg. Add bench, a row
    and a curl (one session only), and a squat from two years ago."""
    seed(conn)
    conn.executemany(
        "INSERT INTO exercise_template (id, title, primary_muscle, secondary_muscles, "
        "fetched_at) VALUES (?, ?, ?, '[]', 'x')",
        [("BP", "Bench Press (Barbell)", "chest"), ("OHP", "Overhead Press (Barbell)",
                                                     "shoulders"),
         ("CU", "Bicep Curl (Dumbbell)", "biceps"), ("LP", "Leg Press (Machine)",
                                                     "quadriceps")])
    for k in range(3):
        wd = TODAY - timedelta(weeks=k, days=1)
        upsert_workout(conn, {
            "id": f"b{k}", "start_time": f"{wd}T17:00:00Z", "updated_at": f"{wd}T18:00:00Z",
            "exercises": [
                {"index": 0, "title": "Bench Press (Barbell)", "exercise_template_id": "BP",
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 100, "reps": 3}]},
                {"index": 1, "title": "Overhead Press (Barbell)", "exercise_template_id": "OHP",
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 60, "reps": 6},
                          {"index": 1, "type": "warmup", "weight_kg": 90, "reps": 1}]},
                {"index": 2, "title": "Leg Press (Machine)", "exercise_template_id": "LP",
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 200, "reps": 10}]},
            ] + ([{"index": 3, "title": "Bicep Curl (Dumbbell)", "exercise_template_id": "CU",
                   "sets": [{"index": 0, "type": "normal", "weight_kg": 20, "reps": 8}]}]
                 if k == 0 else [])}, "Europe/Copenhagen")
    old = TODAY - timedelta(days=730)
    upsert_workout(conn, {
        "id": "old", "start_time": f"{old}T17:00:00Z", "updated_at": f"{old}T18:00:00Z",
        "exercises": [{"index": 0, "title": "Squat (Barbell)", "exercise_template_id": "SQ",
                       "sets": [{"index": 0, "type": "normal", "weight_kg": 200,
                                 "reps": 1}]}]}, "Europe/Copenhagen")


def cfg_male():
    return Config(profile=Profile(sex="male", birth_date="1995-03-01", height_cm=180))


def test_build_compares_main_lifts(conn, base):
    seed_more(conn)
    out = strength.build(conn, cfg_male(), TODAY, base=base, ref="competitors")
    p = out["profile"]
    assert p["sex"] == "M" and p["age"] == "24-34" and p["years"] == 31
    assert p["bw_source"] == "weight trend" and 88 < p["bw"] < 90       # MacrosFirst, not Hevy
    assert out["needs"] == []
    by = {r["lift"]: r for r in out["lifts"]}
    sq = by["squat"]
    # the 200 kg single two years ago is outside the 12-month window
    assert sq["status"] == "ok" and sq["recent"] and sq["best"]["e1rm"] == 175.0
    assert 0 < sq["percentile"] < 100 and sq["group"]["age"] in ("24-34", "all")
    assert sq["history"][0]["month"] == (TODAY - timedelta(days=730)).strftime(
        "%Y-%m")
    assert sq["history"][0]["e1rm"] == 200.0
    assert by["bench"]["best"]["e1rm"] == 110.0 and by["bench"]["status"] == "ok"
    assert by["deadlift"]["status"] == "no_sets"


def test_history_uses_bodyweight_and_age_at_the_time(conn, base):
    seed_more(conn)
    out = strength.build(conn, cfg_male(), TODAY, base=base, ref="competitors")
    sq = next(r for r in out["lifts"] if r["lift"] == "squat")
    first = sq["history"][0]
    # two years ago: before the first weigh-in, so the first trend value; age then 29
    assert first["bw"] == pytest.approx(88, abs=0.2)
    months = [h["month"] for h in sq["history"]]
    assert months == sorted(months) and len(set(months)) == len(months)


def test_balance_rows(conn, base):
    seed_more(conn)
    out = strength.build(conn, cfg_male(), TODAY, base=base, ref="competitors")
    rows = {r["title"]: r for r in out["balance"]}
    assert "Bicep Curl (Dumbbell)" not in rows               # one session only
    assert "Squat (Barbell)" not in rows and "Stretching" not in rows
    ohp = rows["Overhead Press (Barbell)"]
    assert ohp["ref"] == "bench" and ohp["e1rm"] == 72.0      # warm-up 90 x 1 ignored
    assert ohp["pct_of_ref"] == pytest.approx(100 * 72 / 110, abs=0.1)
    assert ohp["sessions"] == 3 and ohp["x_bw"] == pytest.approx(72 / out["profile"]["bw"],
                                                                 abs=0.01)
    lp = rows["Leg Press (Machine)"]
    assert lp["ref"] == "squat" and lp["pct_of_ref"] > 100
    assert [r["ref"] for r in out["balance"]] == ["bench", "squat"]


def test_missing_profile_and_overrides(conn, base):
    seed_more(conn)
    out = strength.build(conn, Config(), TODAY, base=base, ref="competitors")
    assert out["needs"] == ["sex"] and out["profile"]["age"] == "all"
    assert {r["status"] for r in out["lifts"]} == {"no_profile", "no_sets"}
    w = strength.build(conn, Config(), TODAY, sex="F", age="35-39", bw=63, base=base,
                       ref="competitors")
    p = w["profile"]
    assert (p["sex"], p["sex_source"], p["age"], p["bw"], p["bw_source"]) == \
        ("F", "chosen", "35-39", 63, "chosen")
    sq = next(r for r in w["lifts"] if r["lift"] == "squat")
    assert all(h["bw"] == 63 for h in sq["history"])
    for bad in ({"sex": "X"}, {"age": "20-29"}, {"bw": 10.0}, {"bw": float("nan")}):
        with pytest.raises(strength.StrengthError):
            strength.build(conn, Config(), TODAY, base=base, ref="competitors", **bad)


def test_empty_db(conn, base):
    out = strength.build(conn, cfg_male(), TODAY, base=base, ref="competitors")
    assert out["needs"] == ["bodyweight"] and out["balance"] == []
    assert {r["status"] for r in out["lifts"]} == {"no_sets"}


def test_lift_key():
    assert strength.lift_key("Bench press") == "bench"
    assert strength.lift_key("Front squat") == "squat" and strength.lift_key("Row") is None


def test_api(tmp_path):
    cfg = Config(paths=Paths(data_dir=tmp_path))
    c = TestClient(create_app(cfg, syncers=[], today=lambda: date(2026, 12, 8)),
                   base_url="http://127.0.0.1:8765")
    r = c.get("/api/strength")
    assert r.status_code == 200 and r.json()["baseline"]["source"] == "OpenPowerlifting"
    assert c.get("/api/strength?sex=M&age=all&bw=85&ref=competitors").json()["profile"][
        "bw"] == 85
    g = c.get("/api/strength?sex=M&age=30-39&bw=85").json()
    assert g["ref"] == "general" and g["age_groups"][0] == "20-29"
    assert c.get("/api/strength?ref=nope").status_code == 400
    assert c.get("/api/strength?age=24-34").status_code == 400      # not a Cooper band
    assert c.get("/api/strength?sex=Q").status_code == 400


# ---- general population (Cooper) --------------------------------------------------------------
def test_general_band_and_published_points():
    assert general.band(19) == "20-29" and general.band(34) == "30-39"
    assert general.band(60) == "60+" and general.band(None) is None
    # at a published percentile you get exactly that percentile
    r = general.compare("bench", "M", "30-39", 80, 0.93 * 80)
    assert r["percentile"] == pytest.approx(50, abs=0.1) and r["median"] == pytest.approx(74.4)
    assert general.compare("bench", "M", "30-39", 80, 1.08 * 80)["percentile"] == \
        pytest.approx(75, abs=0.1)
    assert general.compare("bench", "F", "20-29", 60, 1.01 * 60)["percentile"] == \
        pytest.approx(95, abs=0.1)
    # beyond the table it keeps rising, within 0.1..99.9
    assert general.compare("bench", "M", "30-39", 80, 300)["percentile"] == 99.9
    assert general.compare("bench", "M", "30-39", 80, 5)["percentile"] == 0.1


def test_general_squat_deadlift_estimated_from_bench():
    b = general.compare("bench", "M", "20-29", 90, 100)
    s = general.compare("squat", "M", "20-29", 90, 100 * general.RATIO["M"]["squat"])
    assert s["percentile"] == pytest.approx(b["percentile"], abs=0.1)
    assert s["group"]["estimated"] and not b["group"]["estimated"]
    c = s["curve"]
    assert len(c) == 99 and all(a[1] < b2[1] for a, b2 in pairwise(c)) and c[0][1] > 0
    assert general.compare("bench", "X", "20-29", 90, 100) is None


def test_build_general(conn, base):
    seed_more(conn)
    out = strength.build(conn, cfg_male(), TODAY, base=base)
    assert out["ref"] == "general" and out["profile"]["age"] == "30-39" and out["needs"] == []
    by = {r["lift"]: r for r in out["lifts"]}
    bench = by["bench"]
    assert bench["status"] == "ok" and not bench["group"]["estimated"]
    # 110 kg at about 89 kg bodyweight = 1.24 x BW: between the 75th and 95th for men 30-39
    assert 75 < bench["percentile"] < 95
    assert by["squat"]["group"]["estimated"]
    # two years ago he was 29: the 20-29 band, so a different table
    assert by["squat"]["history"][0]["age"] == "20-29"
    nobirth = strength.build(conn, Config(profile=Profile(sex="male")), TODAY, base=base)
    assert nobirth["needs"] == ["age"]
    assert strength.build(conn, Config(profile=Profile(sex="male")), TODAY, base=base,
                          age="40-49")["needs"] == []
