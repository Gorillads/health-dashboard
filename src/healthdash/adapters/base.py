"""Adapter contract. One adapter per source; each writes raw payloads, then normalized rows."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass
class SyncResult:
    source: str
    raw_new: int = 0
    upserted: int = 0
    deleted: int = 0
    cursor: str | None = None
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class Adapter(ABC):
    source: str

    @abstractmethod
    def sync(self, conn: sqlite3.Connection, full: bool = False) -> SyncResult:
        """Fetch new data since the stored cursor (or everything if full), store raw, normalize."""


def get_cursor(conn: sqlite3.Connection, source: str) -> str | None:
    row = conn.execute("SELECT cursor FROM sync_state WHERE source = ?", (source,)).fetchone()
    return row["cursor"] if row else None


def record_sync(
    conn: sqlite3.Connection, source: str, cursor: str | None, error: str | None = None
) -> None:
    now = datetime.now(UTC).isoformat()
    conn.execute(
        """
        INSERT INTO sync_state (source, cursor, last_success_at, last_attempt_at, last_error)
        VALUES (?, ?, CASE WHEN ? IS NULL THEN ? END, ?, ?)
        ON CONFLICT (source) DO UPDATE SET
            cursor          = CASE WHEN excluded.last_error IS NULL
                                   THEN excluded.cursor ELSE sync_state.cursor END,
            last_success_at = COALESCE(excluded.last_success_at, sync_state.last_success_at),
            last_attempt_at = excluded.last_attempt_at,
            last_error      = excluded.last_error
        """,
        (source, cursor, error, now, now, error),
    )
