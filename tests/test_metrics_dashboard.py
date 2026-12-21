from datetime import date, timedelta

from healthdash.adapters.hevy.sync import upsert_workout
from healthdash.config import Config
from healthdash.metrics import dashboard

TODAY = date(2026, 12, 8)


def seed(conn):
    start = TODAY - timedelta(days=70)
    rows = []
    for i in range(71):
        d = (start + timedelta(days=i)).isoformat()
        rows += [(d, "kcal_in", "macrosfirst", 3000), (d, "protein_g", "macrosfirst", 170),
                 (d, "kcal_target", "macrosfirst", 3220),
                 (d, "protein_target_g", "macrosfirst", 180)]
        if i % 2 == 0:
            rows.append((d, "weight_kg", "macrosfirst", 88 + i * 0.02))
        rows.append((d, "weight_kg", "hevy", 50))                  # never the truth
    conn.executemany("INSERT INTO daily_metric VALUES (?, ?, ?, ?, 'x')", rows)
    conn.execute("""INSERT INTO nutrition_plan VALUES (1, 'macrosfirst', 'manual', 'maintain',
                    '2026-01-01', 88, 92, 0.0, NULL, '{}', 'x')""")
    conn.executemany(
        "INSERT INTO exercise_template (id, title, primary_muscle, secondary_muscles, "
        "fetched_at) VALUES (?, ?, ?, ?, 'x')",
        [("SQ", "Squat (Barbell)", "quadriceps", '["glutes"]'),
         ("ST", "Stretching", "other", "[]")])
    conn.execute("INSERT INTO muscle_map_override VALUES ('ST', 'exclude', '[]', NULL)")
    for k in range(6):
        wd = TODAY - timedelta(weeks=k, days=3)
        upsert_workout(conn, {
            "id": f"w{k}", "start_time": f"{wd}T17:00:00Z", "updated_at": f"{wd}T18:00:00Z",
            "exercises": [
                {"index": 0, "title": "Squat (Barbell)", "exercise_template_id": "SQ",
                 "sets": [{"index": j, "type": "normal", "weight_kg": 140 + (5 - k) * 2,
                           "reps": 5} for j in range(4)]
                 + [{"index": 4, "type": "warmup", "weight_kg": 60, "reps": 10}]},
                {"index": 1, "title": "Stretching", "exercise_template_id": "ST",
                 "sets": [{"index": 0, "type": "normal", "duration_seconds": 300}]},
            ]}, "Europe/Copenhagen")


def test_build_dashboard_end_to_end(conn):
    seed(conn)
    out = dashboard.build(conn, Config(), TODAY)
    k = out["kpi"]
    assert k["kcal_7d"] == 3000 and k["kcal_target_7d"] == 3220 and k["logged_days_7d"] == 7
    assert 88 < k["trend_kg"] < 90                         # Hevy's 50 kg never used
    # Today's intake is left out as partial
    assert out["daily"][-1]["date"] == "2026-12-08" and out["daily"][-1]["kcal_in"] is None
    # Steady gain of 0.02 kg/day on 3000 kcal: slope TDEE a bit under 3000
    w28 = next(w for w in out["tdee"]["windows"] if w["window_days"] == 28)
    assert 2800 < w28["trend_slope"] < 3000 and w28["quality"] == "good"
    assert k["tdee"] == w28["trend_slope"]
    assert out["tdee"]["formula"] is None and "profile" in out["tdee"]["formula_note"]
    # maintain plan with rate 0 -> band +/- 0.15
    assert out["weight_band"] == {"pct": [-0.15, 0.15], "source": "MacrosFirst plan"}
    # volume: 4 working squat sets -> quads 4, glutes 2; stretching and warm-up excluded
    lw = out["volume"]["by_week"][out["volume"]["last_complete_week"]]
    assert lw == {"quadriceps": 4, "glutes": 2}
    assert len(out["e1rm"]["Squat"]) == 6 and out["e1rm_unmatched"] == ["Bench press",
                                                                       "Deadlift"]
    statuses = {f["rule"]: f["status"] for f in out["flags"]}
    assert statuses["Protein"] == "warn"               # 170 < 180 on all 7 days
    assert statuses["Calories"] == "ok"                # 3000 vs 3220 = -7%
    assert statuses["Strength progress"] == "ok"


def test_build_on_empty_db(conn):
    out = dashboard.build(conn, Config(), TODAY)
    assert out["daily"] == [] and out["kpi"]["trend_kg"] is None
    assert all(f["status"] in ("none", "ok", "warn") for f in out["flags"])


def test_build_training_extras(conn):
    seed(conn)
    conn.execute("INSERT INTO body_measurement VALUES ('2026-11-01', 'waist_cm', 'hevy', 90, 'x')")
    conn.execute("INSERT INTO body_measurement VALUES ('2026-11-01', 'weight_kg', 'hevy', 50, 'x')")
    out = dashboard.build(conn, Config(), TODAY)
    t = out["training"]
    wk = {w["week"]: w for w in t["weeks"]}
    # each seeded week: one session, 4 squat working sets (warm-up and stretching left out)
    s = wk[out["volume"]["last_complete_week"]]
    assert s["sessions"] == 1 and s["working_sets"] == 4 and s["tonnage_kg"] == 4 * 150 * 5
    assert t["rep_ranges"]["1-5"] == 24 and t["rep_ranges"]["6-10"] == 0
    # squat goes up 2 kg every week: 5 PRs after the baseline, newest first
    assert len(t["prs"]) == 5 and t["prs"][0]["weight_kg"] == 150
    assert out["measurements"] == {"waist_cm": [{"date": "2026-11-01", "value": 90}]}
    assert len(out["weekday"]) == 7
    assert out["daily"][0]["date"] == "2026-09-29"           # full history, not 120 days



def test_build_past_week_reads_nothing_later(conn):
    seed(conn)
    live = dashboard.build(conn, Config(), TODAY)
    past = dashboard.build(conn, Config(), TODAY, "w2026-11-18")  # a Wednesday
    p = past["period"]
    assert (p["name"], p["start"], p["end"], p["live"]) == (
        "w2026-11-16", "2026-11-16", "2026-11-22", False)
    assert live["period"]["live"] and live["period"]["name"] == "12w"
    assert past["today"] == "2026-12-08"
    # data ends on that Sunday, and Sunday's intake counts (the day is over)
    assert past["daily"][-1]["date"] == "2026-11-22" and past["daily"][-1]["kcal_in"] == 3000
    assert past["volume"]["last_complete_week"] == "2026-11-16"
    assert past["weekly"][-1]["week"] == "2026-11-16" and past["weekly"][-1]["complete"]
    assert past["training"]["weeks"][-1]["week"] == "2026-11-16"
    assert past["kpi"]["logged_days_7d"] == 7
    # squat sessions after 22 Nov are not seen: fewer e1RM weeks and PRs than live
    assert len(past["e1rm"]["Squat"]) < len(live["e1rm"]["Squat"])
    assert all(p["date"] <= "2026-11-22" for p in past["training"]["prs"])
    assert all(w["week"] <= "2026-11-16" for w in past["e1rm"]["Squat"])


def test_build_period_block(conn):
    seed(conn)
    out = dashboard.build(conn, Config(), TODAY, "4w", compare="prev")
    p = out["period"]
    assert (p["start"], p["end"]) == ("2026-11-11", "2026-12-08")
    assert p["compare"] == {"start": "2026-10-14", "end": "2026-11-10"}
    st, cs = p["stats"], p["compare_stats"]
    assert st["kcal"] == 3000 and st["logged_days"] == 27      # today is partial
    assert st["sessions"] == 4 and st["working_sets"] == 16
    assert st["prs"] == 4 and cs["prs"] == 1                     # baseline on 2 Oct is no PR
    assert st["protein_hit_days"] == 0 and st["kcal_in_band_days"] == 27
    assert st["weight_change_kg"] > 0
    assert [s["start"] for s in p["sparks"]][:2] == ["2026-11-11", "2026-11-16"]
    assert len(p["strip"]) == 52 and p["strip"][-1]["week"] == "2026-12-07"
    assert p["years"] == [2026] and p["first_date"] == "2026-09-29"
    # charts keep 12 weeks of context even for a 4-week period
    assert p["chart_start"] == "2026-09-21" and out["weekly"][0]["week"] == "2026-09-28"
    none = dashboard.build(conn, Config(), TODAY, "4w", compare="none")["period"]
    assert none["compare"] is None and none["compare_stats"] is None
    # a year-ago comparison before the first data point is left out
    assert dashboard.build(conn, Config(), TODAY, "4w", compare="yoy")["period"]["compare"] is None


def test_build_goals_and_sessions(conn):
    seed(conn)
    cfg = Config.model_validate({"goals": {"strength_e1rm_kg": {"Squat": 200}}})
    out = dashboard.build(conn, cfg, TODAY)
    g = out["goals"]
    assert g["weight"]["target_kg"] == 92 and g["weight"]["source"] == "MacrosFirst plan"
    assert g["week"]["week"] == "2026-11-30"           # Tuesday: too early, last week shown
    assert g["week"]["sessions"] == 1 and g["week"]["sessions_target"] == 4
    assert g["strength"][0]["lift"] == "Squat" and g["strength"][0]["status"] == "on_track"
    assert [s["date"] for s in out["sessions"]][-1] == "2026-12-05"
    assert out["sessions"][0].keys() >= {"date", "minutes", "working_sets", "tonnage_kg"}
