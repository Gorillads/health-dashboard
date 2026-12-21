"""Background jobs while the server runs: sync every N minutes, one backup per day.

Uses wall-clock checks every 30 seconds rather than long sleeps, so it copes with the PC
sleeping: on wake-up an overdue sync runs, and a missed nightly backup runs at the first
check after backup_hour (or at the next start if the PC was off).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from healthdash import backup
from healthdash.config import Config

log = logging.getLogger(__name__)
TICK_SECONDS = 30
FIRST_SYNC_DELAY = timedelta(minutes=1)    # let the PC finish logging in first


class Scheduler:
    def __init__(self, cfg: Config, run_sync: Callable[[str], list[dict] | None], *,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        """run_sync(trigger) returns per-source results, or None if a sync was running."""
        self.cfg, self.run_sync, self.now = cfg, run_sync, now
        self.tz = ZoneInfo(cfg.timezone)
        s = cfg.schedule
        self.every = timedelta(minutes=s.sync_every_minutes) if s.sync_every_minutes else None
        self.next_sync: datetime | None = now() + FIRST_SYNC_DELAY if self.every else None
        self.last_sync: dict | None = None
        self.last_backup_error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- jobs ------------------------------------------------------------------------------
    def tick(self) -> None:
        self._maybe_sync()
        self._maybe_backup()

    def _maybe_sync(self) -> None:
        now = self.now()
        if not self.every or now < self.next_sync:
            return
        try:
            res = self.run_sync("schedule")
        except Exception as e:
            log.exception("scheduled sync crashed")
            res = [{"source": "all", "ok": False, "errors": [str(e)]}]
        if res is None:                       # a manual sync is running: try again soon
            self.next_sync = now + timedelta(minutes=5)
            return
        self.next_sync = now + self.every
        bad = [f"{r['source']}: {'; '.join(r['errors'])}" for r in res if not r["ok"]]
        self.last_sync = {"at": now.isoformat(), "ok": not bad, "errors": bad}
        log.info("scheduled sync: %s", "ok" if not bad else " | ".join(bad))

    def backup_due(self) -> bool:
        s = self.cfg.schedule
        if s.backup_keep <= 0:
            return False
        local = self.now().astimezone(self.tz)
        last = backup.latest(self.cfg.paths.backups)
        if last and backup.backup_date(last) >= local.date():
            return False
        if last is None or backup.backup_date(last) < local.date() - timedelta(days=1):
            return True                        # missed at least one night: catch up now
        return local.hour >= s.backup_hour     # last one was yesterday: wait for the hour

    def _maybe_backup(self) -> None:
        if not self.backup_due():
            return
        try:
            p = backup.make(self.cfg.paths.db_path, self.cfg.paths.backups,
                            self.now().astimezone(self.tz), self.cfg.schedule.backup_keep)
            self.last_backup_error = None
            log.info("backup written: %s", p.name)
        except Exception as e:  # noqa: BLE001
            self.last_backup_error = str(e)
            log.error("backup failed: %s", e)

    # ---- thread ------------------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.wait(TICK_SECONDS):
            self.tick()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="hd-scheduler", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def state(self) -> dict:
        last = backup.latest(self.cfg.paths.backups)
        return {"sync_every_minutes": self.cfg.schedule.sync_every_minutes,
                "next_sync_at": self.next_sync.isoformat() if self.next_sync else None,
                "last_sync": self.last_sync,
                **backup_state(self.cfg, last),
                "last_backup_error": self.last_backup_error}


def backup_state(cfg: Config, last: Path | None = None) -> dict:
    last = last if last is not None else backup.latest(cfg.paths.backups)
    return {"backup_keep": cfg.schedule.backup_keep, "backup_hour": cfg.schedule.backup_hour,
            "backup_dir": str(cfg.paths.backups.resolve()),
            "backup_count": len(backup.backups(cfg.paths.backups)),
            "last_backup": last.name if last else None}
