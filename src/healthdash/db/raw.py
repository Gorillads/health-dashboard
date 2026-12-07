"""Raw payload store: every API response / imported record is kept before transformation."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from typing import Any


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def store_raw(
    conn: sqlite3.Connection,
    source: str,
    endpoint: str,
    payload: Any,
    external_id: str | None = None,
    fetched_at: datetime | None = None,
) -> bool:
    """Insert a raw payload. Returns False if an identical payload was already stored."""
    fetched = (fetched_at or datetime.now(UTC)).isoformat()
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO raw_payload
            (source, endpoint, external_id, content_hash, fetched_at, payload)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (source, endpoint, external_id or "", content_hash(payload), fetched,
         canonical_json(payload)),
    )
    return cur.rowcount == 1
