from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from healthdash.metrics import calc as C


def test_ema_carries_forward_and_starts_at_first_weighin():
    t = C.ema_trend([None, 90, None, 91])
    assert t[0] is None and t[1] == 90 and t[2] == 90
    assert t[3] == pytest.approx(90.1)


def test_slope_exact():
    assert C.slope([1, 3, 5, 7]) == pytest.approx(2)
    with pytest.raises(ValueError):
        C.slope([1])


def test_bmr_mifflin_known_values():
    # 80 kg, 180 cm, 30 y: 800 + 1125 - 150 = 1775; male +5, female -161
    assert C.bmr_mifflin(80, 180, 30, "male") == 1780
    assert C.bmr_mifflin(80, 180, 30, "female") == 1614
    with pytest.raises(ValueError):
        C.bmr_mifflin(80, 180, 30, "x")


def test_age_on_birthday_edge():
    assert C.age_on(date(1990, 5, 31), date(2026, 5, 30)) == 35
    assert C.age_on(date(1990, 5, 31), date(2026, 5, 31)) == 36


def days_gaining(n, kcal=3000, start_w=90.0, gain_per_day=0.02, every=1):
    d0 = date(2026, 1, 1)
    out = []
    for i in range(n):
        w = start_w + gain_per_day * i
        out.append({"date": d0 + timedelta(days=i), "kcal_in": kcal,
                    "weight_kg": w if i % every == 0 else None, "trend_kg": w,
                    "expenditure_kcal": None})
    return out


def test_tdee_window_steady_gain():
    # +0.02 kg/day = 154 kcal/day surplus at 7700 kcal/kg -> TDEE 3000 - 154 = 2846
    w = C.tdee_window(days_gaining(28), 28, 7700)
    assert w["trend_slope"] == 2846 and w["endpoints"] == 2846
    assert w["weight_change_kg_per_week"] == pytest.approx(0.14)
    assert w["quality"] == "good" and w["logged_days"] == 28


def test_tdee_window_ignores_unlogged_days():
    ds = days_gaining(28)
    for d in ds[::4]:
        d["kcal_in"] = None          # unlogged, not zero
    w = C.tdee_window(ds, 28, 7700)
    assert w["intake_avg"] == 3000 and w["logged_days"] == 21 and w["quality"] == "low"


def test_tdee_window_without_data():
    ds = days_gaining(14)
    for d in ds:
        d["kcal_in"] = None
    w = C.tdee_window(ds, 14, 7700)
    assert w["quality"] == "none" and w["trend_slope"] is None


def test_tdee_formula_needs_profile():
    empty = SimpleNamespace(height_cm=0, birth_date="", sex="", activity_factor=1.55)
    assert C.tdee_formula(90, empty, date(2026, 12, 8)) == (None, "fill in [profile] in config.toml")
    p = SimpleNamespace(height_cm=180, birth_date="1996-01-01", sex="male", activity_factor=1.5)
    kcal, note = C.tdee_formula(80, p, date(2026, 12, 8))   # age 30 -> BMR 1780
    assert kcal == 2670 and note is None


def test_weekly_averages_and_rate():
    ds = days_gaining(21)                                  # Thu 1 Jan 2026 onwards
    weeks = C.weekly(ds, today=date(2026, 1, 21))
    assert [w["week"] for w in weeks] == ["2025-12-29", "2026-01-05", "2026-01-12",
                                           "2026-01-19"]
    full = weeks[1]
    assert full["complete"] and full["kcal_avg"] == 3000
    assert full["trend_change_kg"] == pytest.approx(0.14)
    assert not weeks[-1]["complete"]


def test_epley():
    assert C.e1rm_epley(100, 5) == pytest.approx(116.667, rel=1e-3)
    assert C.e1rm_epley(100, 1) == 100
    assert C.e1rm_epley(100, 12) is None and C.e1rm_epley(None, 5) is None


def test_set_volume_weighting():
    assert C.set_volume("chest", ["triceps", "shoulders"], 0.5) == {
        "chest": 1, "triceps": 0.5, "shoulders": 0.5}
    assert C.set_volume("exclude", [], 0.5) == {}
    assert C.set_volume(None, ["biceps"], 0.5) == {}
    assert C.set_volume("chest", ["chest", "cardio"], 0.5) == {"chest": 1}


def test_flag_protein_uses_each_days_target():
    days = [{"protein_g": 170, "protein_target_g": 180}] * 3 + \
           [{"protein_g": 190, "protein_target_g": 180}] * 3 + [{"protein_g": None}]
    f = C.flag_protein(days, 999)
    assert f["status"] == "warn" and f["detail"] == "3 of 6 logged days below target"


def test_flag_calories():
    days = [{"kcal_in": 3600, "kcal_target": 3220}] * 7
    assert C.flag_calories(days, 0)["status"] == "warn"
    days = [{"kcal_in": 3300, "kcal_target": 3220}] * 7
    assert C.flag_calories(days, 0)["status"] == "ok"


def test_flag_weight_rate_needs_two_complete_weeks_outside():
    wk = lambda r, c=True: {"complete": c, "rate_pct": r}
    assert C.flag_weight_rate([wk(0.5), wk(0.5)], (-0.15, 0.15))["status"] == "warn"
    assert C.flag_weight_rate([wk(0.5), wk(0.1)], (-0.15, 0.15))["status"] == "ok"
    assert C.flag_weight_rate([wk(0.5), wk(0.5, False)], (-0.15, 0.15))["status"] == "none"


def test_flag_strength_stall():
    weeks = [(date(2026, 10, 5) + timedelta(weeks=i)).isoformat() for i in range(8)]
    rising = [(w, 100 + i * 2) for i, w in enumerate(weeks)]
    flat = [(w, 100.0) for w in weeks]
    f = C.flag_strength({"Squat": rising, "Bench press": flat})
    assert f["status"] == "warn" and f["detail"].startswith("Bench press")
    assert C.flag_strength({})["status"] == "none"


def test_flag_volume_only_tracked_muscles():
    f = C.flag_volume({"chest": 12, "calves": 2}, ["chest", "lats"], (10, 20))
    assert f["status"] == "warn" and "lats (0)" in f["detail"] and "calves" not in f["detail"]
