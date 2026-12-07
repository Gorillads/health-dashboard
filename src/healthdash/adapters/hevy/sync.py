"""Hevy sync: raw first, then normalized rows. Every step is idempotent.

Streams (each has its own row in sync_state):
  hevy:workouts   change feed /v1/workouts/events, cursor = newest event time
  hevy:templates  full refresh, daily or when a workout uses an unknown template
  hevy:routines   full refresh (small)
  hevy:body       full refresh (small, no change feed)
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from healthdash.adapters.base import Adapter, SyncResult, get_cursor, record_sync
from healthdash.adapters.hevy import normalize as N
from healthdash.adapters.hevy.client import EPOCH, HevyClient
from healthdash.db import store_raw, transaction

log = logging.getLogger(__name__)

SOURCE = "hevy"
CURSOR_OVERLAP = timedelta(minutes=10)   # re-read a little; applying events twice is harmless
TEMPLATE_MAX_AGE = timedelta(hours=24)


class HevyAdapter(Adapter):
    source = SOURCE

    def __init__(self, client: HevyClient, tz: str = "Europe/Copenhagen",
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.client = client
        self.tz = tz
        self.now = now

    # ---- orchestration -----------------------------------------------------------------
    def sync(self, conn: sqlite3.Connection, full: bool = False) -> SyncResult:
        res = SyncResult(SOURCE)
        self._run(conn, res, "hevy:workouts", lambda: self._sync_workouts(conn, res, full))
        if full or self._templates_needed(conn):
            self._run(conn, res, "hevy:templates", lambda: self._sync_templates(conn, res))
        self._run(conn, res, "hevy:routines", lambda: self._sync_routines(conn, res))
        self._run(conn, res, "hevy:body", lambda: self._sync_body(conn, res))
        res.cursor = get_cursor(conn, "hevy:workouts")
        return res

    def _run(self, conn, res: SyncResult, stream: str, fn: Callable[[], str | None]) -> None:
        """Run one stream; on failure keep its old cursor, record the error, carry on."""
        try:
            cursor = fn()
        except Exception as e:  # noqa: BLE001 - recorded and reported, other streams continue
            log.error("%s failed: %s", stream, e)
            res.errors.append(f"{stream}: {e}")
            record_sync(conn, stream, get_cursor(conn, stream), error=str(e)[:500])
        else:
            record_sync(conn, stream, cursor)

    # ---- workouts ----------------------------------------------------------------------
    def _sync_workouts(self, conn, res: SyncResult, full: bool) -> str | None:
        cursor = None if full else get_cursor(conn, "hevy:workouts")
        since = EPOCH if cursor is None else N.iso_z(N.parse_ts(cursor) - CURSOR_OVERLAP)
        events = list(self.client.workout_events(since))
        # Order of events across pages is not documented: apply oldest first.
        events.sort(key=lambda e: N.event_time(e) or "")
        newest = N.parse_ts(cursor) if cursor else None

        with transaction(conn):
            for ev in events:
                kind = ev.get("type")
                ext = (ev.get("workout") or {}).get("id") if kind == "updated" else ev.get("id")
                res.raw_new += store_raw(conn, SOURCE, "workouts/events", ev, external_id=ext)
                try:
                    if kind == "updated":
                        res.upserted += upsert_workout(conn, ev["workout"], self.tz)
                    elif kind == "deleted":
                        res.deleted += delete_workout(conn, N._req(ev, "id", "deleted event"))
                    else:
                        res.notes.append(f"ignored unknown event type {kind!r}")
                        continue
                except N.HevyParseError as e:
                    res.notes.append(f"skipped event: {e}")
                    continue
                t = N.event_time(ev)
                if t:
                    ts = N.parse_ts(t)
                    newest = ts if newest is None or ts > newest else newest
        res.notes.append(f"workouts: {len(events)} events since {since}")
        return N.iso_z(newest) if newest else None

    # ---- templates ---------------------------------------------------------------------
    def _templates_needed(self, conn) -> bool:
        row = conn.execute("SELECT last_success_at FROM sync_state WHERE source = 'hevy:templates'"
                           ).fetchone()
        if not row or not row["last_success_at"]:
            return True
        if self.now() - N.parse_ts(row["last_success_at"]) > TEMPLATE_MAX_AGE:
            return True
        return bool(unknown_template_ids(conn))

    def _sync_templates(self, conn, res: SyncResult) -> None:
        templates = list(self.client.exercise_templates())
        fetched = N.iso_z(self.now())
        with transaction(conn):
            for t in templates:
                res.raw_new += store_raw(conn, SOURCE, "exercise_templates", t,
                                         external_id=t.get("id"))
                rec = N.template_record(t) | {"fetched_at": fetched}
                conn.execute(
                    """INSERT INTO exercise_template
                         (id, title, type, primary_muscle, secondary_muscles, equipment,
                          is_custom, fetched_at)
                       VALUES (:id, :title, :type, :primary_muscle, :secondary_muscles,
                               :equipment, :is_custom, :fetched_at)
                       ON CONFLICT (id) DO UPDATE SET
                         title = excluded.title, type = excluded.type,
                         primary_muscle = excluded.primary_muscle,
                         secondary_muscles = excluded.secondary_muscles,
                         equipment = excluded.equipment, is_custom = excluded.is_custom,
                         fetched_at = excluded.fetched_at""", rec)
        res.notes.append(f"templates: {len(templates)}")
        missing = unknown_template_ids(conn)
        if missing:
            res.notes.append(f"{len(missing)} exercise(s) reference unknown templates")

    # ---- routines ----------------------------------------------------------------------
    def _sync_routines(self, conn, res: SyncResult) -> None:
        routines = list(self.client.routines())
        with transaction(conn):
            conn.execute("DELETE FROM routine")
            for r in routines:
                res.raw_new += store_raw(conn, SOURCE, "routines", r, external_id=r.get("id"))
                conn.execute(
                    """INSERT INTO routine (id, title, folder_id, updated_at, created_at,
                                            exercise_count)
                       VALUES (:id, :title, :folder_id, :updated_at, :created_at,
                               :exercise_count)""", N.routine_record(r))
        res.notes.append(f"routines: {len(routines)}")

    # ---- body measurements -------------------------------------------------------------
    def _sync_body(self, conn, res: SyncResult) -> None:
        items = list(self.client.body_measurements())
        now = N.iso_z(self.now())
        with transaction(conn):
            # No change feed: Hevy's full list replaces Hevy's rows (catches deletions).
            conn.execute("DELETE FROM body_measurement WHERE source = ?", (SOURCE,))
            conn.execute("DELETE FROM daily_metric WHERE source = ? AND metric = 'weight_kg'",
                         (SOURCE,))
            for m in items:
                res.raw_new += store_raw(conn, SOURCE, "body_measurements", m,
                                         external_id=m.get("date"))
                for r in N.body_measurement_records(m):
                    conn.execute(
                        "INSERT OR REPLACE INTO body_measurement VALUES (?, ?, ?, ?, ?)",
                        (r["date"], r["type"], SOURCE, r["value"], now))
                    if r["type"] == "weight_kg":
                        # Stored for comparison; metric_source decides it is not the truth.
                        conn.execute(
                            "INSERT OR REPLACE INTO daily_metric VALUES (?, 'weight_kg', ?, ?, ?)",
                            (r["date"], SOURCE, r["value"], now))
        res.notes.append(f"body measurements: {len(items)} dates")


# ---- row writers (module level so tests can call them directly) ----------------------------
def upsert_workout(conn: sqlite3.Connection, raw: dict, tz: str) -> int:
    """Insert or replace one workout with its exercises and sets. Returns 1 if written,
    0 if the stored copy is newer (stale event)."""
    w, exercises, sets = N.workout_records(raw, tz)
    row = conn.execute("SELECT updated_at FROM workout WHERE id = ?", (w["id"],)).fetchone()
    if row and N.parse_ts(row["updated_at"]) > N.parse_ts(w["updated_at"]):
        return 0
    conn.execute(
        """INSERT INTO workout (id, title, routine_id, description, start_time, end_time,
                                local_date, updated_at, created_at)
           VALUES (:id, :title, :routine_id, :description, :start_time, :end_time,
                   :local_date, :updated_at, :created_at)
           ON CONFLICT (id) DO UPDATE SET
             title = excluded.title, routine_id = excluded.routine_id,
             description = excluded.description, start_time = excluded.start_time,
             end_time = excluded.end_time, local_date = excluded.local_date,
             updated_at = excluded.updated_at, created_at = excluded.created_at""", w)
    conn.execute("DELETE FROM workout_exercise WHERE workout_id = ?", (w["id"],))  # cascades
    conn.executemany(
        """INSERT INTO workout_exercise (workout_id, idx, title, exercise_template_id,
                                         superset_id, notes)
           VALUES (:workout_id, :idx, :title, :exercise_template_id, :superset_id, :notes)""",
        exercises)
    conn.executemany(
        """INSERT INTO workout_set (workout_id, exercise_idx, idx, set_type, weight_kg, reps,
                                    distance_m, duration_s, rpe, custom_metric)
           VALUES (:workout_id, :exercise_idx, :idx, :set_type, :weight_kg, :reps,
                   :distance_m, :duration_s, :rpe, :custom_metric)""", sets)
    return 1


def delete_workout(conn: sqlite3.Connection, workout_id: str) -> int:
    return conn.execute("DELETE FROM workout WHERE id = ?", (workout_id,)).rowcount


def unknown_template_ids(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute(
        """SELECT DISTINCT e.exercise_template_id FROM workout_exercise e
           LEFT JOIN exercise_template t ON t.id = e.exercise_template_id
           WHERE e.exercise_template_id IS NOT NULL AND t.id IS NULL""")]
