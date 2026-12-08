"""FastAPI app: GET /api/dashboard, POST /api/sync, and the static page.

Security for a localhost-only app:
- binds to 127.0.0.1 (see cli.serve)
- TrustedHostMiddleware rejects other Host headers, which blocks DNS-rebinding pages from
  reading /api/dashboard through the user's browser
- POST /api/sync requires the X-Healthdash header; a cross-site form or fetch cannot send it
  without a CORS preflight, which this app never approves
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from healthdash.config import Config, get_secrets
from healthdash.db import connect, migrate
from healthdash.metrics import dashboard

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


def default_syncers(cfg: Config) -> list[tuple[str, Callable]]:
    """(name, fn(conn) -> SyncResult) for every source with a key configured."""
    s = get_secrets()
    out = []
    if s.hevy_api_key:
        def hevy(conn):
            from healthdash.adapters.hevy.client import HevyClient
            from healthdash.adapters.hevy.sync import HevyAdapter
            with HevyClient(s.hevy_api_key.get_secret_value()) as c:
                return HevyAdapter(c, tz=cfg.timezone).sync(conn)
        out.append(("Hevy", hevy))
    if s.macrosfirst_api_key:
        def mf(conn):
            from healthdash.adapters.macrosfirst.client import MacrosFirstClient
            from healthdash.adapters.macrosfirst.sync import MacrosFirstAdapter
            with MacrosFirstClient(s.macrosfirst_api_key.get_secret_value()) as c:
                return MacrosFirstAdapter(c, tz=cfg.timezone).sync(conn)
        out.append(("MacrosFirst", mf))
    return out


def create_app(cfg: Config, *, syncers: list[tuple[str, Callable]] | None = None,
               today: Callable[[], date] | None = None,
               allowed_hosts: list[str] | None = None) -> FastAPI:
    app = FastAPI(title="healthdash", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=allowed_hosts or ["127.0.0.1", "localhost"])
    tz = ZoneInfo(cfg.timezone)
    today = today or (lambda: datetime.now(tz).date())
    sync_lock = threading.Lock()

    def db():
        conn = connect(cfg.paths.db_path)
        migrate(conn)
        return conn

    @app.get("/api/dashboard")
    def get_dashboard(week: date | None = None):
        """week: any date in a past week (YYYY-MM-DD) to view that week; omit for live."""
        conn = db()
        try:
            return dashboard.build(conn, cfg, today(), week)
        finally:
            conn.close()

    @app.post("/api/sync")
    def post_sync(x_healthdash: str | None = Header(default=None)):
        if x_healthdash != "1":
            raise HTTPException(403, "missing X-Healthdash header")
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, "a sync is already running")
        try:
            conn = db()
            results = []
            for name, fn in (syncers if syncers is not None else default_syncers(cfg)):
                started = datetime.now(UTC)
                try:
                    r = fn(conn)
                    results.append({"source": name, "ok": not r.errors, "errors": r.errors,
                                    "notes": r.notes, "written": r.upserted,
                                    "seconds": (datetime.now(UTC) - started).seconds})
                except Exception as e:  # noqa: BLE001 - reported to the page
                    log.error("sync %s failed: %s", name, e)
                    results.append({"source": name, "ok": False, "errors": [str(e)],
                                    "notes": [], "written": 0})
            conn.close()
            return {"results": results}
        finally:
            sync_lock.release()

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
