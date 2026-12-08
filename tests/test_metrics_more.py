from datetime import date, timedelta

from healthdash.metrics import calc

TODAY = date(2026, 12, 8)  # a Tuesday


def test_rep_range_buckets():
    assert [calc.rep_range(r) for r in (0, None, 1, 5, 6, 10, 11, 15, 16, 30)] == [
        None, None, "1-5", "1-5", "6-10", "6-10", "11-15", "11-15", "16+", "16+"]


def test_weekday_intake_skips_unlogged_days():
    start = date(2026, 11, 2)  # Monday
    days = []
    for i in range(14):
        d = start + timedelta(days=i)
        days.append({"date": d, "kcal_in": None if d.weekday() == 6 else 2000 + 100 * d.weekday(),
                     "kcal_target": 2500})
    out = calc.weekday_intake(days, n_weeks=2)
    assert out[0] == {"weekday": 0, "kcal_avg": 2000, "target_avg": 2500, "logged": 2}
    assert out[5]["kcal_avg"] == 2500
    assert out[6] == {"weekday": 6, "kcal_avg": None, "target_avg": 2500, "logged": 0}


def test_pr_events_baseline_then_improvements():
    def s(d, w, r, t="Squat"):
        return {"date": d, "title": t, "weight_kg": w, "reps": r}
    sets = [
        s("2026-10-01", 100, 5),                  # baseline, not a PR
        s("2026-10-01", 90, 5),                   # weaker set same day ignored
        s("2026-10-08", 100, 5),                  # equal, not a PR
        s("2026-10-15", 105, 5),                  # PR
        s("2026-10-15", 200, 12),                 # too many reps for e1RM: ignored
        s("2026-10-22", 60, 8, t="Row"),          # baseline for another lift
        s("2026-10-29", 110, 3),                  # 121 < 122.5: no PR
        s("2026-11-05", 120, 1),                  # 120 < 122.5: no PR
        s("2026-11-12", 125, 1),                  # PR
    ]
    out = calc.pr_events(sets)
    assert [(p["date"], p["exercise"]) for p in out] == [
        ("2026-10-15", "Squat"), ("2026-11-12", "Squat")]
    assert out[0]["prev_e1rm"] == round(100 * (1 + 5 / 30), 1)
    assert out[1]["e1rm"] == 125


def test_training_weeks_fills_empty_weeks():
    sess = [{"date": date(2026, 12, 1), "minutes": 60, "working_sets": 20, "tonnage_kg": 5000},
            {"date": date(2026, 12, 3), "minutes": None, "working_sets": 10, "tonnage_kg": 0},
            {"date": date(2026, 11, 1), "minutes": 50, "working_sets": 5, "tonnage_kg": 100}]
    out = calc.training_weeks(sess, TODAY, 3)
    assert [w["week"] for w in out] == ["2026-11-23", "2026-11-30", "2026-12-07"]
    assert out[0]["sessions"] == 0 and out[0]["avg_minutes"] is None
    assert out[1] == {"week": "2026-11-30", "complete": True, "sessions": 2, "minutes": 60,
                      "avg_minutes": 60, "working_sets": 30, "tonnage_kg": 5000}
    assert out[2]["complete"] is False


def test_wearable_tdee_uses_worn_days_only():
    start = date(2026, 11, 1)
    days = []
    for i in range(14):
        days.append({"date": start + timedelta(days=i), "kcal_in": None, "weight_kg": None,
                     "trend_kg": None,
                     "kcal_out": 3000 if i % 2 == 0 else 1900,   # odd days: watch off
                     "steps": 9000 if i % 2 == 0 else 200})
    w = calc.tdee_window(days, 14, 7700)
    assert w["wearable_days"] == 7 and w["wearable"] == 3000
    for d in days[:2]:
        d["steps"] = 0                                         # now under half the days worn
    w = calc.tdee_window(days, 14, 7700)
    assert w["wearable_days"] == 6 and w["wearable"] is None
