"""Logging with secret redaction.

Any value registered via register_secret() is replaced by '***' in every log record,
including exception text. Secrets from Secrets() are registered automatically.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRETS: set[str] = set()
_MIN_LEN = 6  # avoid redacting trivially short strings


def register_secret(value: str | None) -> None:
    if value and len(value) >= _MIN_LEN:
        _SECRETS.add(value)


def redact(text: str) -> str:
    for s in sorted(_SECRETS, key=len, reverse=True):
        text = text.replace(s, "***")
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if _SECRETS:
            record.msg = redact(record.getMessage())
            record.args = None
            if record.exc_info and not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            if record.exc_text:
                record.exc_text = redact(record.exc_text)
        return True


def setup_logging(level: int = logging.INFO, file: Path | None = None) -> None:
    """Log to the console, or to `file` (rotated at 1 MB, 3 old files kept)."""
    from healthdash.config import get_secrets

    s = get_secrets()
    for v in (s.hevy_api_key, s.macrosfirst_api_key):
        if v is not None:
            register_secret(v.get_secret_value())

    if file is not None:
        file.parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = RotatingFileHandler(file, maxBytes=1_000_000, backupCount=3,
                                                       encoding="utf-8")
    else:
        handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # httpx logs full URLs at INFO; keep it quiet.
    logging.getLogger("httpx").setLevel(logging.WARNING)
