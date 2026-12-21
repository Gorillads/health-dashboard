from datetime import date

from fastapi.testclient import TestClient
from test_metrics_dashboard import TODAY, seed

from healthdash.config import Config, Paths
from healthdash.metrics import recap
from healthdash.web.app import create_app


def test_months_clip_and_flag_partial():
    m = recap.months(date(2026, 1, 15), date(2026, 3, 31))
    assert m == [(date(2026, 1, 15), date(2026, 1, 31), True),
                 (date(2026, 2, 1), date(2026, 2, 28), False),
                 (date(2026, 3, 1), date(2026, 3, 31), False)]
    assert recap.months(date(2026, 12, 1), date(2026, 12, 8)) == [
        (date(2026, 12, 1), date(2026, 12, 8), True)]


def test_longest_run():
    assert recap.longest_run([3, 4, 1, 3, 3, 3, 0], 3) == 3
    assert recap.longest_run([], 3) == 0


def test_facts_patterns():
    rows = [{"date": f"2026-11-{d:02d}", "kcal_in": 3000 if d % 7 not in (0, 1) else 3400,
             "workouts": 1 if d in (2, 4, 9) else 0, "tonnage_kg": 5000 if d == 9 else 1000 * (d in (2, 4))}
            for d in range(1, 15)]
    wo = [{"date": "2026-11-02", "start_h": 17.5, "minutes": 60},
          {"date": "2026-11-04", "start_h": 18.0, "minutes": 75},
          {"date": "2026-11-09", "start_h": 17.0, "minutes": 50}]
    f = recap.facts(rows, wo, 2)
    assert f["favourite_day"] == "Monday" and f["favourite_day_workouts"] == 2
    assert f["usual_start"] == 17.5 and f["longest_workout_min"] == 75
    assert f["heaviest_week"] == "2026-11-09" and f["heaviest_week_kg"] == 5000
    assert f["longest_run_weeks"] == 1          # week of 2 Nov has 2, week of 9 Nov has 1
    assert f["weekend_kcal_diff"] == 400        # 1 Nov is a Sunday; weekends ate 3400
    assert recap.facts([], [], 3)["favourite_day"] is None


def test_build(conn):
    seed(conn)
    out = recap.build(conn, Config(), TODAY, "12w")
    assert out["stats"]["sessions"] == 6 and len(out["days"]) == 84
    assert out["top_exercises"] == [{"title": "Squat (Barbell)", "sets": 24}]
    assert out["totals"]["reps"] == 120
    sq = next(s for s in out["strength"] if s["lift"] == "Squat")
    assert sq["start_kg"] is None                # no squats in the first 4 of the 12 weeks
    six = recap.build(conn, Config(), TODAY, "custom", date(2026, 10, 29), TODAY)
    sq = next(s for s in six["strength"] if s["lift"] == "Squat")
    assert sq["start_kg"] < sq["end_kg"] and sq["records"] == 5
    assert out["months"][0]["partial"] and sum(m["sessions"] for m in out["months"]) == 6
    assert out["facts"]["favourite_day"] == "Saturday"   # TODAY - 3 days is a Saturday
    assert out["compare_stats"] is None          # the 12 weeks before hold no data
    assert six["compare_stats"] is not None


def test_api(tmp_path):
    c = TestClient(create_app(Config(paths=Paths(data_dir=tmp_path)), syncers=[],
                              today=lambda: TODAY), base_url="http://127.0.0.1:8765")
    body = c.get("/api/recap?period=12m").json()
    assert body["stats"]["sessions"] == 0 and body["top_exercises"] == []
    assert c.get("/api/recap?period=nope").status_code == 400
