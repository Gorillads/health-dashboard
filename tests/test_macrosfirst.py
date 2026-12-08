from datetime import UTC, date, datetime, timedelta

import pytest
from mf_fake import TOKEN, FakeMacrosFirst, day

from healthdash.adapters.base import get_cursor
from healthdash.adapters.macrosfirst import normalize as N
from healthdash.adapters.macrosfirst.client import MacrosFirstClient
from healthdash.adapters.macrosfirst.sync import MacrosFirstAdapter, windows
from healthdash.http import RetryPolicy

FAST = RetryPolicy(on_rate_limit=(0,), on_server_error=(0,))
# 23:30 UTC on 7 Dec is already 8 Dec in Copenhagen
NOW = datetime(2026, 12, 7, 23, 30, tzinfo=UTC)
TODAY = date(2026, 12, 8)


# ---- normalize ---------------------------------------------------------------------------
def test_unlogged_day_is_not_zero_intake():
    m = N.day_metrics(day("2026-12-01", weight=90.1))
    assert "kcal_in" not in m and "protein_g" not in m
    assert m["weight_kg"] == 90.1 and m["kcal_target"] == 2800


def test_logged_day_metrics():
    m = N.day_metrics(day("2026-12-01", 2750, 185, 290, 85))
    assert m["kcal_in"] == 2750 and m["protein_g"] == 185 and m["fiber_g"] == 30
    assert m["protein_target_g"] == 180 and "weight_kg" not in m


def test_day_with_empty_meal_shell_is_not_logged():
    d = day("2026-12-01", meals=[{"name": "Lunch", "calories": 0, "foods": []}])
    assert not N.is_logged(d)


def test_summary_expenditure_optional():
    assert N.summary_metrics({"date": "2026-12-01", "expenditure": None}) == {}
    assert N.summary_metrics({"date": "2026-12-01", "expenditure": {"kcal": 3010,
                                                                     "mode": "holding"}}) == \
        {"expenditure_kcal": 3010.0}


def test_plan_record_enums():
    r = N.plan_record({"mode": 1, "weight_goal": 2, "schedule": {}})
    assert r["mode"] == "copilot" and r["weight_goal"] == "maintain"


def test_windows_respect_62_days():
    w = list(windows(date(2026, 1, 1), date(2026, 5, 10)))
    assert [(b - a).days + 1 for a, b in w] == [62, 62, 6]
    assert w[0][0] == date(2026, 1, 1) and w[-1][1] == date(2026, 5, 10)


def test_client_refuses_more_than_62_days():
    c = MacrosFirstClient(TOKEN, transport=FakeMacrosFirst().transport())
    with pytest.raises(ValueError):
        c.days(date(2026, 1, 1), date(2026, 3, 5))


def test_client_has_no_write_methods():
    assert not [m for m in dir(MacrosFirstClient) if m.startswith(("post", "put", "patch",
                                                                   "delete", "create",
                                                                   "update", "set"))]


# ---- sync --------------------------------------------------------------------------------
@pytest.fixture
def fake():
    f = FakeMacrosFirst()
    start = date(2026, 6, 1)
    for i in range((TODAY - start).days + 1):
        d = (start + timedelta(days=i)).isoformat()
        if i % 10 == 9:
            f.days[d] = day(d, weight=88 + i * 0.02)          # weigh-in, no food logged
        else:
            f.days[d] = day(d, 2700 + i % 5 * 50, 180, 300, 80, weight=88 + i * 0.02)
        f.expenditure[d] = 3000
    return f


def adapter(fake, token=TOKEN, now=NOW):
    client = MacrosFirstClient(token, transport=fake.transport(), policy=FAST,
                               sleep=lambda s: None)
    return MacrosFirstAdapter(client, tz="Europe/Copenhagen", now=lambda: now)


def val(conn, d, metric, source="macrosfirst"):
    r = conn.execute("SELECT value FROM daily_metric WHERE date=? AND metric=? AND source=?",
                     (d, metric, source)).fetchone()
    return r and r[0]


def test_backfill_walks_back_until_history_ends(conn, fake):
    res = adapter(fake).sync(conn)
    assert res.errors == []
    n_days = (TODAY - date(2026, 6, 1)).days + 1
    logged = conn.execute("SELECT COUNT(*) FROM daily_metric WHERE metric='kcal_in'").fetchone()[0]
    assert logged == n_days - n_days // 10
    assert val(conn, "2026-06-01", "weight_kg") == pytest.approx(88.0)
    assert val(conn, "2026-06-10", "kcal_in") is None           # weigh-in only day
    assert val(conn, "2026-06-10", "weight_kg") is not None
    assert get_cursor(conn, "macrosfirst:days") == "2026-12-08"
    days_calls = [c for c in fake.calls if c.url.path == "/v1/days"]
    # 191 days of data = 4 windows, then 2 empty windows before stopping
    assert len(days_calls) == 6


def test_incremental_rereads_lookback_and_applies_edits_and_deletions(conn, fake):
    adapter(fake).sync(conn)
    fake.calls.clear()
    fake.days["2026-11-30"] = day("2026-11-30", 3100, 200, 320, 90, weight=91.0)   # edited
    fake.days["2026-12-01"] = day("2026-12-01", weight=91.1)                       # log cleared
    later = NOW + timedelta(days=1)
    res = adapter(fake, now=later).sync(conn)
    assert res.errors == []
    days_call = next(c for c in fake.calls if c.url.path == "/v1/days")
    assert days_call.url.params["from_date"] == "2026-11-24"   # cursor 12-08 minus 14 days
    assert days_call.url.params["to_date"] == "2026-12-09"
    assert val(conn, "2026-11-30", "kcal_in") == 3100
    assert val(conn, "2026-12-01", "kcal_in") is None
    assert val(conn, "2026-12-01", "weight_kg") == 91.1
    assert get_cursor(conn, "macrosfirst:days") == "2026-12-09"


def test_resync_does_not_duplicate(conn, fake):
    a = adapter(fake)
    a.sync(conn)
    before = conn.execute("SELECT COUNT(*) FROM daily_metric").fetchone()[0]
    res = a.sync(conn, full=True)
    assert res.raw_new == 0
    assert conn.execute("SELECT COUNT(*) FROM daily_metric").fetchone()[0] == before


def test_macrosfirst_is_source_of_truth_for_weight_and_intake(conn, fake):
    adapter(fake).sync(conn)
    conn.execute("INSERT INTO daily_metric VALUES ('2026-12-02', 'weight_kg', 'hevy', 80, 'x')")
    conn.execute("INSERT INTO daily_metric VALUES ('2026-12-02', 'steps', 'google_health', "
                 "12000, 'x')")
    got = {r["metric"]: (r["source"], r["value"]) for r in conn.execute(
        "SELECT * FROM daily_metric_resolved WHERE date = '2026-12-02'")}
    assert got["weight_kg"][0] == "macrosfirst"
    assert got["kcal_in"][0] == "macrosfirst" and got["kcal_target"] == ("macrosfirst", 2800)
    assert got["expenditure_kcal"] == ("macrosfirst", 3000)
    assert got["steps"] == ("google_health", 12000)       # MacrosFirst steps stored, not used


def test_plan_stored_and_missing_plan_tolerated(conn, fake):
    adapter(fake).sync(conn)
    p = conn.execute("SELECT * FROM nutrition_plan").fetchone()
    assert p["mode"] == "autopilot" and p["weight_goal"] == "gain" and p["weekly_rate_pct"] == 0.25
    fake.plan = None
    res = adapter(fake).sync(conn)
    assert res.errors == [] and "no nutritional plan" in res.notes


def test_bad_token_fails_cleanly_and_keeps_cursor(conn, fake):
    adapter(fake).sync(conn)
    cursor = get_cursor(conn, "macrosfirst:days")
    res = adapter(fake, token="mf_live_wrong_token_xyz").sync(conn)
    assert len(res.errors) == 2 and all("401" in e for e in res.errors)
    assert all("mf_live_wrong_token_xyz" not in e for e in res.errors)
    assert get_cursor(conn, "macrosfirst:days") == cursor


def test_window_is_atomic_on_failure(conn, fake):
    a = adapter(fake)
    a.sync(conn)
    before = conn.execute("SELECT COUNT(*) FROM daily_metric").fetchone()[0]
    fake.fail_next = [500, 500]                       # /v1/days fails after retry
    res = a.sync(conn)
    assert res.errors
    assert conn.execute("SELECT COUNT(*) FROM daily_metric").fetchone()[0] == before
