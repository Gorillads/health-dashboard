from healthdash.adapters.base import get_cursor, record_sync
from healthdash.db import connect, migrate, schema_version, store_raw


def test_migrate_is_idempotent(tmp_path):
    c = connect(tmp_path / "x.sqlite")
    first = migrate(c)
    assert first and schema_version(c) == len(first)
    assert migrate(c) == []


def test_raw_dedup_ignores_key_order(conn):
    assert store_raw(conn, "hevy", "workouts", {"a": 1, "b": 2}, external_id="w1")
    assert not store_raw(conn, "hevy", "workouts", {"b": 2, "a": 1}, external_id="w1")
    # changed content for same id is a new version, kept
    assert store_raw(conn, "hevy", "workouts", {"a": 1, "b": 3}, external_id="w1")
    assert conn.execute("SELECT COUNT(*) FROM raw_payload").fetchone()[0] == 2


def test_resolved_view_picks_source_of_truth(conn):
    rows = [
        ("2026-12-01", "weight_kg", "macrosfirst", 90.1),
        ("2026-12-01", "weight_kg", "health_connect", 90.3),
        ("2026-12-01", "weight_kg", "hevy", 89.0),
        ("2026-12-01", "steps", "health_connect", 12000),
        ("2026-12-01", "steps", "google_health", 11500),
    ]
    conn.executemany(
        "INSERT INTO daily_metric (date, metric, source, value, updated_at) "
        "VALUES (?, ?, ?, ?, 'now')", rows)
    got = {r["metric"]: (r["source"], r["value"])
           for r in conn.execute("SELECT * FROM daily_metric_resolved")}
    assert got == {"weight_kg": ("macrosfirst", 90.1), "steps": ("google_health", 11500)}


def test_failed_sync_keeps_previous_cursor(conn):
    record_sync(conn, "hevy", "2026-12-01T00:00:00Z")
    record_sync(conn, "hevy", "2026-12-02T00:00:00Z", error="HTTP 503")
    assert get_cursor(conn, "hevy") == "2026-12-01T00:00:00Z"
    row = conn.execute("SELECT * FROM sync_state").fetchone()
    assert row["last_error"] == "HTTP 503" and row["last_success_at"] is not None
    record_sync(conn, "hevy", "2026-12-03T00:00:00Z")
    assert get_cursor(conn, "hevy") == "2026-12-03T00:00:00Z"
    assert conn.execute("SELECT last_error FROM sync_state").fetchone()[0] is None
