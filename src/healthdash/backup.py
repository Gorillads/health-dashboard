"""Database backups: a consistent copy via SQLite's online backup, newest N kept.

Only the database is copied. OAuth tokens and .env stay out of backups on purpose, so a
backup folder in OneDrive never holds secrets.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime
from pathlib import Path

NAME = re.compile(r"^healthdash-(\d{4}-\d{2}-\d{2})-(\d{4})\.sqlite$")


class BackupError(RuntimeError):
    pass


def backups(folder: Path) -> list[Path]:
    """Backup files in folder, oldest first (names sort by time)."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and NAME.match(p.name))


def backup_date(p: Path) -> date:
    return date.fromisoformat(NAME.match(p.name).group(1))


def latest(folder: Path) -> Path | None:
    b = backups(folder)
    return b[-1] if b else None


def make(db_path: Path, folder: Path, now_local: datetime, keep: int) -> Path:
    """Copy db_path to folder/healthdash-YYYY-MM-DD-HHMM.sqlite, check it, prune to `keep`
    (keep <= 0 keeps everything). Safe while the app reads or writes the database."""
    if not db_path.exists():
        raise BackupError(f"no database at {db_path}")
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f"healthdash-{now_local:%Y-%m-%d-%H%M}.sqlite"
    tmp = final.with_name(final.name + ".partial")
    tmp.unlink(missing_ok=True)
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode = DELETE")   # one self-contained file
            ok = dst.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            dst.close()
    finally:
        src.close()
    if ok != "ok":
        tmp.unlink(missing_ok=True)
        raise BackupError(f"backup failed its integrity check: {ok}")
    tmp.replace(final)
    if keep > 0:
        for old in backups(folder)[:-keep]:
            old.unlink(missing_ok=True)
    return final
