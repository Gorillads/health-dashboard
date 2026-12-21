from datetime import date, timedelta

from healthdash.metrics import goals

END = date(2026, 12, 9)   # a Wednesday


def _days(n, start_kg, per_day, end=END):
    first = end - timedelta(days=n - 1)
    return [{"date": first + timedelta(days=i), "trend_kg": start_kg + i * per_day}
            for i in range(n)]


def test_weight_goal_on_track_with_eta():
    days = _days(60, 86.0, 0.01)                  # +0.07 kg/week
    plan = {"target_weight_kg": 92, "start_weight_kg": 85.0}
    g = goals.weight_goal(days, plan, None, END)
    assert g["source"] == "MacrosFirst plan" and g["target_kg"] == 92 and g["start_kg"] == 85.0
    assert g["current_kg"] == 86.59 and g["rate_kg_week"] == 0.07
    assert g["status"] == "on_track"
    assert g["weeks_to_go"] == round((92 - 86.59) / 0.07, 1)
    assert g["eta"] == (END + timedelta(days=round(g["weeks_to_go"] * 7))).isoformat()
    assert g["progress"] == round((86.59 - 85) / 7, 3)


def test_weight_goal_states_and_override():
    flat = _days(60, 86.0, 0.0)
    assert goals.weight_goal(flat, {"target_weight_kg": 92}, None, END)["status"] == "flat"
    down = _days(60, 86.0, -0.01)
    g = goals.weight_goal(down, {"target_weight_kg": 92}, None, END)
    assert g["status"] == "away" and g["eta"] is None
    g = goals.weight_goal(down, {"target_weight_kg": 92}, 80.0, END)    # config wins
    assert g["source"] == "your settings" and g["status"] == "on_track" and g["start_kg"] == 86.0
    assert goals.weight_goal(flat, {"target_weight_kg": 86.0}, None, END)["status"] == "reached"
    assert goals.weight_goal(flat, None, None, END) is None             # no goal anywhere
    assert goals.weight_goal([], {"target_weight_kg": 92}, None, END) is None
    # nothing after `end` is used
    assert goals.weight_goal(_days(80, 86.0, 0.01, END + timedelta(days=20)),
                             {"target_weight_kg": 92}, None, END)["current_kg"] == 86.59


def _week_days(monday, n, **kw):
    return [{"date": monday + timedelta(days=i), "kcal_in": 3000, "kcal_target": 3200,
             "protein_g": 170, "protein_target_g": 160, **kw} for i in range(n)]


def test_week_targets_uses_previous_week_early_in_the_week():
    mon = date(2026, 11, 30)
    days = _week_days(mon, 7) + _week_days(mon + timedelta(days=7), 2)
    days[1]["protein_g"] = 100                                    # one day under
    days[2]["kcal_in"] = 4000                                     # one day out of band
    days[3]["kcal_in"] = None                                     # not logged
    sess = [{"date": mon + timedelta(days=i)} for i in (0, 2, 4)]
    vol = {mon.isoformat(): {"chest": 12, "lats": 8, "quads": 25}}
    t = goals.week_targets(days, sess, vol, date(2026, 12, 8), sessions_target=4,
                           tracked=["chest", "lats", "quads"], band=(10, 20))
    assert t["week"] == "2026-11-30" and t["complete"] and t["days"] == 7
    assert t["logged_days"] == 6 and t["protein_days"] == 5 and t["kcal_band_days"] == 5
    assert t["sessions"] == 3 and t["sessions_target"] == 4
    assert (t["muscles_in_band"], t["muscles_tracked"]) == (1, 3)
    t = goals.week_targets(days, sess, vol, END, sessions_target=4, tracked=[], band=(10, 20))
    assert t["week"] == "2026-12-07" and t["days"] == 3 and not t["complete"]


def test_strength_goals():
    weeks = [(date(2026, 9, 14) + timedelta(weeks=i)).isoformat() for i in range(13)]
    e1rm = {"Squat": [(w, 180 + i) for i, w in enumerate(weeks)],        # +1 kg/week
            "Bench press": [(w, 140) for w in weeks],                    # flat
            "Deadlift": [(weeks[-1], 260)]}
    out = {g["lift"]: g for g in goals.strength_goals(
        e1rm, {"Squat": 200, "Bench press": 150, "Deadlift": 250, "OHP": 100, "Row": 0}, END)}
    assert out["Squat"]["current_kg"] == 192 and out["Squat"]["rate_kg_week"] == 1.0
    assert out["Squat"]["status"] == "on_track" and out["Squat"]["weeks_to_go"] == 8.0
    assert out["Bench press"]["status"] == "flat"
    assert out["Deadlift"]["status"] == "reached" and out["Deadlift"]["progress"] == 1.0
    assert out["OHP"]["status"] == "no_data" and "Row" not in out
    # a past end date ignores later weeks
    past = goals.strength_goals(e1rm, {"Squat": 200}, date(2026, 10, 14))[0]
    assert past["current_kg"] == 184
