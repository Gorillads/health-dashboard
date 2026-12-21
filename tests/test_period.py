from datetime import date, timedelta

import pytest

from healthdash.metrics import period
from healthdash.metrics.period import PeriodError

TODAY = date(2026, 12, 9)          # a Wednesday
FIRST = date(2025, 1, 6)


def test_resolve_presets():
    r = lambda p, **kw: period.resolve(p, TODAY, FIRST, **kw)[1:]
    assert r("week") == (date(2026, 12, 7), TODAY)
    assert r("4w") == (date(2026, 11, 12), TODAY)
    assert r(None) == r("12w") == (TODAY - timedelta(days=83), TODAY)
    assert r("12m") == (TODAY - timedelta(days=364), TODAY)
    assert r("all") == (FIRST, TODAY)
    assert r("y2025") == (date(2025, 1, 1), date(2025, 12, 31))
    assert r("y2026") == (date(2026, 1, 1), TODAY)                 # clipped to today
    assert period.resolve("w2026-11-19", TODAY, FIRST) == (
        "w2026-11-16", date(2026, 11, 16), date(2026, 11, 22))
    assert r("w2026-12-08") == (date(2026, 12, 7), TODAY)          # this week, so far
    # custom: order does not matter, end clipped to today
    assert r("custom", start=date(2027, 1, 1), end=date(2026, 10, 1)) == (date(2026, 10, 1), TODAY)


@pytest.mark.parametrize("p,kw", [("nope", {}), ("y2027", {}), ("w2027-01-04", {}),
                                  ("w2026-13-01", {}), ("custom", {"start": TODAY}),
                                  ("custom", {"start": date(2027, 1, 1), "end": date(2027, 2, 1)})])
def test_resolve_rejects(p, kw):
    with pytest.raises(PeriodError):
        period.resolve(p, TODAY, FIRST, **kw)


def test_compare_ranges():
    s, e = date(2026, 11, 2), date(2026, 11, 29)                    # 28 days
    assert period.compare_range(s, e, "prev") == (date(2026, 10, 5), date(2026, 11, 1))
    assert period.compare_range(s, e, "yoy") == (date(2025, 11, 3), date(2025, 11, 30))
    assert period.compare_range(s, e, "yoy")[0].weekday() == s.weekday()
    assert period.compare_range(s, e, "none") is None
    with pytest.raises(PeriodError):
        period.compare_range(s, e, "bad")


def test_chart_start_and_buckets():
    assert period.chart_start(date(2026, 12, 7), TODAY) == date(2026, 9, 21)    # 12 weeks
    assert period.chart_start(date(2025, 1, 8), TODAY) == date(2025, 1, 6)      # long period
    b = period.week_buckets(date(2026, 11, 26), date(2026, 12, 9))
    assert b == [(date(2026, 11, 26), date(2026, 11, 29)), (date(2026, 11, 30), date(2026, 12, 6)),
                 (date(2026, 12, 7), date(2026, 12, 9))]


def _days(start, n, over=None):
    out = []
    for i in range(n):
        d = {"date": start + timedelta(days=i), "kcal_in": 3000, "protein_g": 170,
             "carbs_g": 350, "fat_g": 100, "fiber_g": None, "water_ml": None,
             "kcal_target": 3200, "protein_target_g": 160, "weight_kg": 80 if i % 2 else None,
             "trend_kg": 80 + i * 0.01, "steps": 9000, "kcal_out": 3100, "resting_hr": 55,
             "hrv_ms": 50, "sleep_min": 420, "expenditure_kcal": None}
        d.update((over or {}).get(i, {}))
        out.append(d)
    return out


def test_stats_averages_counts_and_unknowns():
    start = date(2026, 11, 1)
    days = _days(start, 60, {
        40: {"kcal_in": None, "protein_g": None},                     # not logged: unknown
        41: {"kcal_in": 4000},                                         # outside the 10% band
        42: {"protein_g": 100},                                        # below protein target
        43: {"steps": 200, "kcal_out": 1500},                          # watch not worn
        44: {"sleep_min": None}})
    sessions = [{"date": start + timedelta(days=i), "minutes": 60 + i, "working_sets": 20,
                 "tonnage_kg": 10000} for i in (35, 38, 42, 55)]
    prs = [{"date": (start + timedelta(days=i)).isoformat()} for i in (38, 50)]
    s, e = start + timedelta(days=35), start + timedelta(days=48)        # 14 days
    st = period.stats(days, sessions, prs, s, e, tdee_days=28)
    assert st["days"] == 14 and st["logged_days"] == 13
    assert st["kcal"] == round((12 * 3000 + 4000) / 13)
    assert st["kcal_in_band_days"] == 12 and st["protein_hit_days"] == 12
    assert st["sessions"] == 3 and st["training_min"] == 95 + 98 + 102
    assert st["avg_session_min"] == 98 and st["tonnage_kg"] == 30000 and st["working_sets"] == 60
    assert st["prs"] == 1
    assert st["steps"] == 9000 and st["kcal_out"] == 3100 and st["worn_days"] == 13
    assert st["sleep_h"] == 7.0
    # trend from the day before the period to its last day: 14 days x 0.01 kg
    assert st["weight_kg"] == 80.48 and st["weight_change_kg"] == 0.14
    assert st["rate_pct_week"] == round(0.14 / 80.34 * 100 / 2, 3)
    assert st["tdee"] is not None
    # nothing after the period is read
    assert period.stats(days[:49], sessions, prs, s, e, tdee_days=28) == st


def test_stats_empty_period():
    st = period.stats([], [], [], date(2026, 1, 1), date(2026, 1, 7))
    assert st["days"] == 7 and st["kcal"] is None and st["weight_kg"] is None
    assert st["sessions"] == 0 and st["tdee"] is None and st["sleep_h"] is None


def test_sparks_and_strip():
    start = date(2026, 11, 26)
    days = _days(start, 14)
    sessions = [{"date": date(2026, 12, 1), "minutes": 60, "working_sets": 20, "tonnage_kg": 9000}]
    sp = period.sparks(days, sessions, [], start, TODAY)
    assert [x["start"] for x in sp] == ["2026-11-26", "2026-11-30", "2026-12-07"]
    assert [x["days"] for x in sp] == [4, 7, 3] and sp[1]["sessions"] == 1
    days[2]["kcal_in"] = None                                         # 28 Nov not logged
    st = period.strip(days, sessions, TODAY, n_weeks=3)
    assert [w["week"] for w in st] == ["2026-11-23", "2026-11-30", "2026-12-07"]
    assert st[0]["days"] == [0, 0, 0, 1, 1, 0, 1]
    assert st[1]["days"][1] == 2                                      # trained Tuesday
    assert st[2]["days"] == [1, 1, 1, None, None, None, None]        # future days
