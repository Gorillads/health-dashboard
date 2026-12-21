from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_metrics_dashboard import TODAY, seed

from healthdash.config import Config, Paths
from healthdash.metrics import correlate
from healthdash.metrics.period import PeriodError
from healthdash.web.app import create_app


def test_fit_line_and_r():
    f = correlate.fit([(1, 3), (2, 5), (3, 7), (4, 9), (5, 11)])
    assert f["b"] == pytest.approx(2) and f["a"] == pytest.approx(1) and f["r"] == 1.0
    g = correlate.fit([(1, 5), (2, 4), (3, 5), (4, 4), (5, 5), (6, 4)])
    assert abs(g["r"]) < 0.3
    assert correlate.fit([(1, 1)] * 4) is None                     # too few points
    assert correlate.fit([(1, 1), (1, 2), (1, 3), (1, 4), (1, 5)]) is None  # x constant


def test_strength_words():
    assert [correlate.strength(r) for r in (0.05, -0.2, 0.4, -0.8)] == [
        "none", "weak", "moderate", "strong"]


def test_window_widens_short_periods():
    end = date(2026, 12, 6)
    assert correlate.window(date(2026, 11, 30), end, "week") == (date(2025, 12, 8), True)
    assert correlate.window(date(2026, 1, 1), end, "week") == (date(2026, 1, 1), False)
    assert correlate.window(date(2026, 11, 30), end, "day") == (end - timedelta(days=89), True)


def test_complete_weeks_only():
    w = correlate.complete_weeks(date(2026, 11, 4), date(2026, 11, 29))
    assert w == [(date(2026, 11, 9), date(2026, 11, 15)), (date(2026, 11, 16), date(2026, 11, 22)),
                 (date(2026, 11, 23), date(2026, 11, 29))]


def test_energy_balance_break_even():
    # gain 100 g a week for every 100 kcal over 3000
    ws = [(date(2026, 1, 5) + timedelta(weeks=i),
           {"kcal": 2800 + 100 * i, "weight_change_kg": (-200 + 100 * i) / 1000, "logged_days": 7})
          for i in range(6)]
    ws.append((date(2026, 3, 1), {"kcal": 5000, "weight_change_kg": 0.5, "logged_days": 2}))
    out = correlate.energy_balance(ws)
    assert len(out["points"]) == 6 and out["break_even_kcal"] == 3000
    assert out["fit"]["strength"] == "strong"


def test_sleep_vs_usual_volume():
    rows = []
    for i in range(4):   # four Mondays: usual 1000 kg
        d = date(2026, 11, 2) + timedelta(weeks=i)
        rows.append({"date": d.isoformat(), "workouts": 1, "tonnage_kg": 800 + 100 * i,
                     "sleep_min": 360 + 60 * i})
    rows.append({"date": "2026-11-03", "workouts": 1, "tonnage_kg": 900, "sleep_min": 400})
    out = correlate.sleep_training(rows)
    assert [p["x"] for p in out["points"]] == [6, 7, 8, 9]          # Tuesday: one workout only
    assert out["points"][0]["y"] == pytest.approx(800 / 950 - 1, abs=1e-3)


def test_build_and_errors(conn):
    seed(conn)
    out = correlate.build(conn, Config(), TODAY, "12w", x="kcal", y="sets", by="day")
    assert out["any"]["by"] == "day" and out["any"]["points"]
    assert all(p["date"] < TODAY.isoformat() for p in out["any"]["points"])
    with pytest.raises(PeriodError, match="weekly only"):
        correlate.build(conn, Config(), TODAY, "12w", x="weight_change", y="kcal", by="day")
    with pytest.raises(PeriodError, match="unknown metric"):
        correlate.build(conn, Config(), TODAY, "12w", x="nope")
    same = correlate.build(conn, Config(), TODAY, "12w", x="kcal", y="kcal")
    assert same["any"]["points"] == []


def test_api(tmp_path):
    c = TestClient(create_app(Config(paths=Paths(data_dir=tmp_path)), syncers=[],
                              today=lambda: TODAY), base_url="http://127.0.0.1:8765")
    r = c.get("/api/correlations?period=12w&x=kcal&y=weight_change")
    assert r.status_code == 200 and r.json()["energy"]["fit"] is None
    assert c.get("/api/correlations?x=weight_change&by=day").status_code == 400
