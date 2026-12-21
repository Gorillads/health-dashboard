from datetime import date

import pytest
from fastapi.testclient import TestClient
from test_metrics_dashboard import TODAY, seed

from healthdash.config import Config, Goals, Paths
from healthdash.metrics import compare, exercises
from healthdash.metrics.period import PeriodError
from healthdash.web.app import create_app


def test_compare_two_weeks(conn):
    seed(conn)
    out = compare.build(conn, Config(), TODAY,
                        (date(2026, 11, 30), date(2026, 12, 6)),
                        (date(2026, 11, 23), date(2026, 11, 29)))
    a, b = out["a"], out["b"]
    assert len(a["days"]) == 7 and a["days"][0]["date"] == "2026-11-30"
    assert a["stats"]["sessions"] == 1 and b["stats"]["sessions"] == 1
    assert a["stats"]["kcal"] == 3000
    # one workout of 4 working squat sets in each week; other days trained zero
    assert sum(d["sets"] for d in a["days"]) == 4
    assert sorted(d["workouts"] for d in a["days"]) == [0] * 6 + [1]
    assert a["stats"]["tonnage_kg"] > b["stats"]["tonnage_kg"]   # heavier each week


def test_compare_clamps_to_today_and_marks_open_days(conn):
    seed(conn)
    out = compare.build(conn, Config(), TODAY, (date(2026, 12, 7), date(2026, 12, 13)),
                        (date(2026, 11, 30), date(2026, 12, 6)))
    assert out["a"]["end"] == "2026-12-08" and len(out["a"]["days"]) == 2
    assert out["a"]["days"][-1]["train_min"] is None      # today is still open


@pytest.mark.parametrize(("a", "msg"), [
    ((date(2026, 12, 5), date(2026, 12, 1)), "start before"),
    ((date(2027, 1, 1), date(2027, 1, 7)), "not started"),
    ((date(2024, 1, 1), date(2026, 1, 1)), "at most"),
])
def test_compare_bad_ranges(conn, a, msg):
    with pytest.raises(PeriodError, match=msg):
        compare.build(conn, Config(), TODAY, a, (date(2026, 11, 1), date(2026, 11, 7)))


def test_catalog_hides_excluded_and_counts_working_sets(conn):
    seed(conn)
    cat = exercises.catalog(conn)
    assert [c["title"] for c in cat] == ["Squat (Barbell)"]     # stretching is "exclude"
    assert cat[0]["sessions"] == 6 and cat[0]["sets"] == 24    # warm-ups left out
    assert cat[0]["last_date"] == "2026-12-05"


def test_detail_sessions_prs_and_goal(conn):
    seed(conn)
    cfg = Config(goals=Goals(strength_e1rm_kg={"Squat": 180}))
    out = exercises.detail(conn, cfg, ["Squat (Barbell)", "Nope"])
    sq = out["Squat (Barbell)"]
    assert len(sq["sessions"]) == 6 and sq["lift"] == "Squat" and sq["goal_kg"] == 180
    last = sq["sessions"][-1]
    assert last["top_kg"] == 150 and last["n_sets"] == 4 and last["volume_kg"] == 3000
    assert last["e1rm"] == 175.0                                 # 150 x (1 + 5/30)
    assert len(sq["prs"]) == 5                                   # first session = baseline
    assert out["Nope"]["sessions"] == [] and out["Nope"]["goal_kg"] is None


def test_epley_limit_leaves_e1rm_empty_for_high_reps():
    rows = [{"id": "w", "local_date": "2026-01-01", "weight_kg": 20, "reps": 15}]
    s = exercises.sessions(rows, max_reps=10)[0]
    assert s["e1rm"] is None and s["top_kg"] == 20 and s["volume_kg"] == 300


def test_api(tmp_path, conn):
    cfg = Config(paths=Paths(data_dir=tmp_path))
    c = TestClient(create_app(cfg, syncers=[], today=lambda: TODAY),
                   base_url="http://127.0.0.1:8765")
    r = c.get("/api/compare", params={"a_start": "2026-12-01", "a_end": "2026-12-07",
                                      "b_start": "2026-11-24", "b_end": "2026-11-30"})
    assert r.status_code == 200 and len(r.json()["b"]["days"]) == 7
    r = c.get("/api/compare", params={"a_start": "2026-12-07", "a_end": "2026-12-01",
                                      "b_start": "2026-11-24", "b_end": "2026-11-30"})
    assert r.status_code == 400
    assert c.get("/api/exercises").json()["exercises"] == []
    assert c.get("/api/exercises/detail?title=A&title=B").json()["A"]["sessions"] == []
