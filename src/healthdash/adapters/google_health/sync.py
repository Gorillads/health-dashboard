"""Google Health sync. Past days change (late watch syncs, sleep processing), so each sync
re-reads a rolling window and replaces Google Health's rows for exactly those dates.

Streams (rows in sync_state), cursor = last date synced (local date):
  google:rollups  steps, total-calories, active-energy-burned (dailyRollUp)
  google:daily    resting heart rate, heart rate variability (daily data types)
  google:sleep    minutes asleep per wake-up date, naps left out
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from healthdash.adapters.base import Adapter, SyncResult, get_cursor, record_sync
from healthdash.adapters.google_health import normalize as N
from healthdash.adapters.google_health.client import GoogleHealthClient, rollup_max_days
from healthdash.adapters.google_health.oauth import ReauthRequired
from healthdash.db import store_raw, transaction

log = logging.getLogger(__name__)

SOURCE = "google_health"
LOOKBACK = timedelta(days=7)
BACKFILL_DAYS = 365
STREAMS = ("google:rollups", "google:daily", "google:sleep")


def chunks(start: date, end: date, size: int):
    """[start, end) in pieces of at most `size` days."""
    cur = start
    while cur < end:
        nxt = min(cur + timedelta(days=size), end)
        yield cur, nxt
        cur = nxt


class GoogleHealthAdapter(Adapter):
    source = SOURCE

    def __init__(self, client: GoogleHealthClient, tz: str = "Europe/Copenhagen",
                 now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 backfill_days: int = BACKFILL_DAYS):
        self.client, self.tz, self.now = client, ZoneInfo(tz), now
        self.backfill_days = backfill_days

    def today(self) -> date:
        return self.now().astimezone(self.tz).date()

    def sync(self, conn: sqlite3.Connection, full: bool = False) -> SyncResult:
        res = SyncResult(SOURCE)
        for stream, fn in (("google:rollups", self._rollups), ("google:daily", self._daily),
                           ("google:sleep", self._sleep)):
            try:
                start, end = self._range(conn, stream, full)
                fn(conn, res, start, end)
            except ReauthRequired as e:
                # Every stream needs the same sign-in: report once, mark all, stop.
                res.errors.append(str(e))
                for s in STREAMS:
                    record_sync(conn, s, get_cursor(conn, s), error=str(e)[:500])
                break
            except Exception as e:  # noqa: BLE001 - recorded, other streams continue
                log.error("%s failed: %s", stream, e)
                res.errors.append(f"{stream}: {e}")
                record_sync(conn, stream, get_cursor(conn, stream), error=str(e)[:500])
            else:
                record_sync(conn, stream, (end - timedelta(days=1)).isoformat())
                res.notes.append(f"{stream}: {start} to {end - timedelta(days=1)}")
        res.cursor = get_cursor(conn, "google:rollups")
        return res

    def _range(self, conn, stream: str, full: bool) -> tuple[date, date]:
        """[start, end): end is tomorrow, so today's running totals are included."""
        today = self.today()
        cursor = None if full else get_cursor(conn, stream)
        start = (date.fromisoformat(cursor) - LOOKBACK if cursor
                 else today - timedelta(days=self.backfill_days))
        return start, today + timedelta(days=1)

    def _replace(self, conn, res: SyncResult, metrics: tuple[str, ...], start: date,
                 end: date, values: dict[str, dict[date, float]]) -> None:
        now = datetime.now(UTC).isoformat()
        with transaction(conn):
            conn.execute(
                f"""DELETE FROM daily_metric WHERE source = ? AND date >= ? AND date < ?
                    AND metric IN ({",".join("?" * len(metrics))})""",
                (SOURCE, start.isoformat(), end.isoformat(), *metrics))
            rows = [(d.isoformat(), m, SOURCE, v, now) for m, by_day in values.items()
                    for d, v in by_day.items() if start <= d < end and v is not None]
            conn.executemany("INSERT INTO daily_metric VALUES (?, ?, ?, ?, ?)", rows)
            res.upserted += len(rows)

    # ---- streams -----------------------------------------------------------------------
    def _rollups(self, conn, res: SyncResult, start: date, end: date) -> None:
        for dtype, (_, _, metric) in N.ROLLUPS.items():
            for a, b in chunks(start, end, rollup_max_days(dtype)):
                points = list(self.client.daily_rollup(dtype, a, b))
                vals: dict[date, float] = {}
                with transaction(conn):
                    for p in points:
                        res.raw_new += store_raw(conn, SOURCE, f"rollup/{dtype}", p)
                for p in points:
                    try:
                        d, v = N.rollup_value(dtype, p)
                    except N.GoogleHealthParseError as e:
                        res.notes.append(f"skipped {dtype}: {e}")
                        continue
                    if v is not None:
                        vals[d] = v
                self._replace(conn, res, (metric,), a, b, {metric: vals})

    def _daily(self, conn, res: SyncResult, start: date, end: date) -> None:
        rng = (start.isoformat(), end.isoformat())
        out: dict[str, dict[date, float]] = {"resting_hr": {}, "hrv_ms": {}}
        for dtype, field, metric, parse in (
                ("daily-resting-heart-rate", "daily_resting_heart_rate", "resting_hr",
                 N.resting_hr),
                ("daily-heart-rate-variability", "daily_heart_rate_variability", "hrv_ms",
                 N.hrv)):
            flt = f'{field}.date >= "{rng[0]}" AND {field}.date < "{rng[1]}"'
            points = list(self.client.list_points(dtype, flt))
            with transaction(conn):
                for p in points:
                    res.raw_new += store_raw(conn, SOURCE, dtype, p)
            for p in points:
                try:
                    d, v = parse(p)
                except N.GoogleHealthParseError as e:
                    res.notes.append(f"skipped {dtype}: {e}")
                    continue
                if v is not None:
                    out[metric][d] = v
        self._replace(conn, res, ("resting_hr", "hrv_ms"), start, end, out)

    def _sleep(self, conn, res: SyncResult, start: date, end: date) -> None:
        flt = (f'sleep.interval.civil_end_time >= "{start.isoformat()}" AND '
               f'sleep.interval.civil_end_time < "{end.isoformat()}"')
        points = list(self.client.list_points("sleep", flt, page_size=25))
        with transaction(conn):
            for p in points:
                res.raw_new += store_raw(conn, SOURCE, "sleep", p,
                                         external_id=p.get("name"))
        good = []
        for p in points:
            try:
                N.sleep_session(p)
                good.append(p)
            except N.GoogleHealthParseError as e:
                res.notes.append(f"skipped sleep: {e}")
        self._replace(conn, res, ("sleep_min",), start, end,
                      {"sleep_min": N.sleep_by_day(good)})
