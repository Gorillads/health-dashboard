import logging
from datetime import UTC, datetime

import pytest
from hevy_fake import API_KEY, FakeHevy, make_workout, template

from healthdash.adapters.base import get_cursor
from healthdash.adapters.hevy.client import HevyClient
from healthdash.adapters.hevy.sync import HevyAdapter
from healthdash.http import RetryPolicy

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
FAST = RetryPolicy(on_rate_limit=(0, 0), on_server_error=(0, 0))


@pytest.fixture
def fake():
    f = FakeHevy()
    for i in range(23):  # 3 pages of events
        day = 1 + i
        f.put(make_workout(f"w{i:02}", f"2026-11-{day:02}T17:00:00Z",
                           f"2026-11-{day:02}T18:30:00Z"))
    return f


def adapter(fake, key=API_KEY):
    client = HevyClient(key, transport=fake.transport(), policy=FAST, sleep=lambda s: None)
    return HevyAdapter(client, tz="Europe/Copenhagen", now=lambda: NOW)


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_backfill_reads_all_pages(conn, fake):
    res = adapter(fake).sync(conn)
    assert res.errors == []
    assert count(conn, "workout") == 23 and count(conn, "workout_set") == 69
    assert count(conn, "exercise_template") == 2
    assert get_cursor(conn, "hevy:workouts") == "2026-11-23T18:30:00.000Z"
    events_calls = [c for c in fake.calls if c.url.path == "/v1/workouts/events"]
    assert len(events_calls) == 3
    assert all(c.url.params["pageSize"] == "10" for c in events_calls)


def test_incremental_uses_cursor_with_overlap(conn, fake):
    a = adapter(fake)
    a.sync(conn)
    fake.calls.clear()
    fake.put(make_workout("new", "2026-12-01T17:00:00Z", "2026-12-01T18:30:00Z"))
    res = a.sync(conn)
    since = next(c for c in fake.calls if c.url.path == "/v1/workouts/events").url.params["since"]
    assert since == "2026-11-23T18:20:00.000Z"          # cursor minus 10 min
    assert res.upserted == 2                              # new one + overlap re-applied
    assert count(conn, "workout") == 24
    assert get_cursor(conn, "hevy:workouts") == "2026-12-01T18:30:00.000Z"


def test_edit_replaces_sets(conn, fake):
    a = adapter(fake)
    a.sync(conn)
    fake.put(make_workout("w05", "2026-11-06T17:00:00Z", "2026-12-02T09:00:00Z", n_sets=1))
    a.sync(conn)
    n = conn.execute("SELECT COUNT(*) FROM workout_set WHERE workout_id='w05'").fetchone()[0]
    assert n == 1 and count(conn, "workout_set") == 67


def test_delete_event_cascades(conn, fake):
    a = adapter(fake)
    a.sync(conn)
    fake.delete("w03", "2026-12-03T10:00:00Z")
    res = a.sync(conn)
    assert res.deleted == 1
    assert conn.execute("SELECT 1 FROM workout WHERE id='w03'").fetchone() is None
    assert conn.execute("SELECT COUNT(*) FROM workout_exercise WHERE workout_id='w03'"
                        ).fetchone()[0] == 0
    assert count(conn, "workout_set") == 66


def test_stale_event_does_not_overwrite_newer(conn, fake):
    from healthdash.adapters.hevy.sync import upsert_workout
    a = adapter(fake)
    a.sync(conn)
    old = make_workout("w01", "2026-11-02T17:00:00Z", "2026-01-01T00:00:00Z", n_sets=9)
    assert upsert_workout(conn, old, "UTC") == 0
    assert conn.execute("SELECT COUNT(*) FROM workout_set WHERE workout_id='w01'"
                        ).fetchone()[0] == 3


def test_full_resync_is_idempotent(conn, fake):
    a = adapter(fake)
    first = a.sync(conn, full=True)
    second = a.sync(conn, full=True)
    assert first.raw_new > 0 and second.raw_new == 0       # raw deduplicated by content hash
    assert count(conn, "workout") == 23 and count(conn, "workout_set") == 69


def test_unknown_template_triggers_refresh(conn, fake):
    a = adapter(fake)
    a.sync(conn)
    fake.templates.append(template("CUSTOM1", "other", (), custom=True))
    fake.put(make_workout("c1", "2026-12-04T17:00:00Z", "2026-12-04T18:00:00Z",
                          template="CUSTOM1"))
    fake.calls.clear()
    a.sync(conn)
    assert any(c.url.path == "/v1/exercise_templates" for c in fake.calls)
    assert conn.execute("SELECT is_custom FROM exercise_template WHERE id='CUSTOM1'"
                        ).fetchone()[0] == 1


def test_templates_not_refetched_when_fresh(conn, fake):
    a = adapter(fake)
    a.sync(conn)
    fake.calls.clear()
    a.sync(conn)
    assert not any(c.url.path == "/v1/exercise_templates" for c in fake.calls)


def test_body_measurements_replace_and_feed_weight_as_non_truth(conn, fake):
    fake.body = [{"date": "2026-12-01", "weight_kg": 90.2, "waist": 84},
                 {"date": "2026-12-02", "weight_kg": 90.0}]
    a = adapter(fake)
    a.sync(conn)
    assert count(conn, "body_measurement") == 3
    fake.body = fake.body[1:]                                    # deleted in Hevy
    a.sync(conn)
    assert count(conn, "body_measurement") == 1
    assert conn.execute("SELECT COUNT(*) FROM daily_metric WHERE source='hevy'").fetchone()[0] == 1
    # Health Connect is the source of truth for weight, so the resolver ignores Hevy's value.
    assert conn.execute("SELECT COUNT(*) FROM daily_metric_resolved").fetchone()[0] == 0


def test_one_failing_stream_keeps_cursor_and_others_run(conn, fake):
    a = adapter(fake)
    a.sync(conn)
    cursor = get_cursor(conn, "hevy:workouts")
    fake.put(make_workout("late", "2026-12-05T17:00:00Z", "2026-12-05T18:00:00Z"))
    fake.fail_next = [503, 503, 503]               # exhausts retries on the events call
    res = a.sync(conn)
    assert len(res.errors) == 1 and res.errors[0].startswith("hevy:workouts")
    assert get_cursor(conn, "hevy:workouts") == cursor
    assert conn.execute("SELECT 1 FROM workout WHERE id='late'").fetchone() is None
    err = conn.execute("SELECT last_error FROM sync_state WHERE source='hevy:workouts'"
                       ).fetchone()[0]
    assert "503" in err
    a.sync(conn)                                    # next run catches up
    assert conn.execute("SELECT 1 FROM workout WHERE id='late'").fetchone() is not None


def test_rate_limit_is_retried(conn, fake):
    fake.fail_next = [429]
    res = adapter(fake).sync(conn)
    assert res.errors == [] and count(conn, "workout") == 23


def test_bad_key_reports_error_without_leaking_it(conn, fake, caplog):
    bad = "wrong-key-abcdef123456"
    with caplog.at_level(logging.DEBUG):
        res = adapter(fake, key=bad).sync(conn)
    assert res.errors and all("401" in e for e in res.errors)
    assert bad not in caplog.text and all(bad not in e for e in res.errors)


def test_parse_error_skips_event_and_continues(conn, fake):
    broken = make_workout("bad", "2026-12-05T17:00:00Z", "2026-12-05T18:00:00Z")
    broken["start_time"] = None
    fake.put(broken)
    res = adapter(fake).sync(conn)
    assert res.errors == [] and count(conn, "workout") == 23
    assert any("skipped event" in n for n in res.notes)
    # raw payload still kept for later re-parsing
    assert conn.execute("SELECT 1 FROM raw_payload WHERE external_id='bad'").fetchone()


def test_missing_key_rejected():
    with pytest.raises(ValueError):
        HevyClient("")
