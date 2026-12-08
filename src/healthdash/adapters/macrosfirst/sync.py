"""MacrosFirst sync. No change feed exists and past days can change, so each sync
re-reads a rolling window and replaces MacrosFirst's rows for exactly those dates.

Streams (rows in sync_state):
  macrosfirst:days  cursor = last date synced (local date)
  macrosfirst:plan  latest Nutritional Plan
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from healthdash.adapters.base import Adapter, SyncResult, get_cursor, record_sync
from healthdash.adapters.macrosfirst import normalize as N
from healthdash.adapters.macrosfirst.client import MAX_DAYS_PER_CALL, MacrosFirstClient
from healthdash.db import store_raw, transaction
from healthdash.http import ApiError

log = logging.getLogger(__name__)

SOURCE = "macrosfirst"
LOOKBACK = timedelta(days=14)       # edits to recent days are picked up
BACKFILL_MAX_DAYS = 5 * 366         # never walk back further than this
BACKFILL_EMPTY_WINDOWS = 2          # stop after this many 62-day windows without data


def windows(start: date, end: date, size: int = MAX_DAYS_PER_CALL) -> Iterator[tuple[date, date]]:
    """Split [start, end] into consecutive windows of at most `size` days, oldest first."""
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=size - 1), end)
        yield cur, stop
        cur = stop + timedelta(days=1)


class MacrosFirstAdapter(Adapter):
    source = SOURCE

    def __init__(self, client: MacrosFirstClient, tz: str = "Europe/Copenhagen",
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.client = client
        self.tz = ZoneInfo(tz)
        self.now = now

    def today(self) -> date:
        return self.now().astimezone(self.tz).date()

    def sync(self, conn: sqlite3.Connection, full: bool = False) -> SyncResult:
        res = SyncResult(SOURCE)
        self._run(conn, res, "macrosfirst:days", lambda: self._sync_days(conn, res, full))
        self._run(conn, res, "macrosfirst:plan", lambda: self._sync_plan(conn, res))
        res.cursor = get_cursor(conn, "macrosfirst:days")
        return res

    def _run(self, conn, res: SyncResult, stream: str, fn: Callable[[], str | None]) -> None:
        try:
            cursor = fn()
        except Exception as e:  # noqa: BLE001 - recorded and reported, other streams continue
            log.error("%s failed: %s", stream, e)
            res.errors.append(f"{stream}: {e}")
            record_sync(conn, stream, get_cursor(conn, stream), error=str(e)[:500])
        else:
            record_sync(conn, stream, cursor)

    # ---- days --------------------------------------------------------------------------
    def _sync_days(self, conn, res: SyncResult, full: bool) -> str:
        today = self.today()
        cursor = None if full else get_cursor(conn, "macrosfirst:days")
        if cursor is None:
            n = self._backfill(conn, res, today)
            res.notes.append(f"backfill: {n} days with data")
        else:
            start = date.fromisoformat(cursor) - LOOKBACK
            n = sum(self._sync_window(conn, res, a, b) for a, b in windows(start, today))
            res.notes.append(f"days {start} to {today}: {n} with data")
        return today.isoformat()

    def _backfill(self, conn, res: SyncResult, today: date) -> int:
        """Walk back in 62-day windows until history runs out."""
        total, empty, end = 0, 0, today
        limit = today - timedelta(days=BACKFILL_MAX_DAYS)
        while end >= limit and empty < BACKFILL_EMPTY_WINDOWS:
            start = max(end - timedelta(days=MAX_DAYS_PER_CALL - 1), limit)
            n = self._sync_window(conn, res, start, end)
            total += n
            empty = empty + 1 if n == 0 else 0
            end = start - timedelta(days=1)
        return total

    def _sync_window(self, conn, res: SyncResult, start: date, end: date) -> int:
        """Fetch one window and replace MacrosFirst's rows for those dates.
        Returns the number of dates that had any data."""
        days = self.client.days(start, end)
        summary = self.client.summary_days(start, end)
        now = datetime.now(UTC).isoformat()
        metrics: dict[str, dict[str, float]] = {}
        with transaction(conn):
            for d in days:
                res.raw_new += store_raw(conn, SOURCE, "days", d, external_id=d.get("day"))
                try:
                    metrics.setdefault(d["day"][:10], {}).update(N.day_metrics(d))
                except (N.MacrosFirstParseError, KeyError, TypeError, ValueError) as e:
                    res.notes.append(f"skipped day: {e}")
            for s in summary:
                res.raw_new += store_raw(conn, SOURCE, "summary/days", s,
                                         external_id=s.get("date"))
                try:
                    metrics.setdefault(s["date"][:10], {}).update(N.summary_metrics(s))
                except (N.MacrosFirstParseError, KeyError, TypeError, ValueError) as e:
                    res.notes.append(f"skipped summary day: {e}")
            conn.execute("DELETE FROM daily_metric WHERE source = ? AND date BETWEEN ? AND ?",
                         (SOURCE, start.isoformat(), end.isoformat()))
            rows = [(d, m, SOURCE, v, now) for d, ms in metrics.items()
                    if start.isoformat() <= d <= end.isoformat() for m, v in ms.items()]
            conn.executemany("INSERT INTO daily_metric VALUES (?, ?, ?, ?, ?)", rows)
            res.upserted += len(rows)
        return sum(1 for ms in metrics.values()
                   if "kcal_in" in ms or "weight_kg" in ms)

    # ---- nutritional plan --------------------------------------------------------------
    def _sync_plan(self, conn, res: SyncResult) -> None:
        try:
            plan = self.client.nutritional_plan()
        except ApiError as e:
            if e.status == 404:
                res.notes.append("no nutritional plan")
                return
            raise
        rec = N.plan_record(plan) | {"source": SOURCE,
                                     "fetched_at": datetime.now(UTC).isoformat()}
        with transaction(conn):
            res.raw_new += store_raw(conn, SOURCE, "nutritional-plan", plan)
            conn.execute(
                """INSERT OR REPLACE INTO nutrition_plan
                     (id, source, mode, weight_goal, start_date, start_weight_kg,
                      target_weight_kg, weekly_rate_pct, next_check_in_date, schedule, fetched_at)
                   VALUES (1, :source, :mode, :weight_goal, :start_date, :start_weight_kg,
                           :target_weight_kg, :weekly_rate_pct, :next_check_in_date, :schedule,
                           :fetched_at)""", rec)
        res.notes.append(f"plan: {rec['mode']}, goal {rec['weight_goal']}, "
                         f"rate {rec['weekly_rate_pct']} %/wk")
        return
