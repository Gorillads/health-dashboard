"""FastAPI app: GET /api/dashboard, POST /api/sync, and the static page.

Security for a localhost-only app:
- binds to 127.0.0.1 (see cli.serve)
- TrustedHostMiddleware rejects other Host headers, which blocks DNS-rebinding pages from
  reading /api/dashboard through the user's browser
- POST /api/sync, POST /api/shutdown and PUT /api/settings require the X-Healthdash header; a cross-site form or fetch cannot send it
  without a CORS preflight, which this app never approves
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from healthdash import settings
from healthdash.config import Config, get_secrets
from healthdash.db import connect, migrate
from healthdash.metrics import compare, correlate, dashboard, exercises, recap, strength
from healthdash.metrics.period import PeriodError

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
    from healthdash.adapters.google_health import setup as gsetup
    if s.google_oauth_client_file and gsetup.token_store(cfg).path.exists():
        def google(conn):
            from healthdash.adapters.google_health.client import GoogleHealthClient
            from healthdash.adapters.google_health.sync import GoogleHealthAdapter
            with GoogleHealthClient(gsetup.manager(cfg).access_token) as c:
                return GoogleHealthAdapter(c, tz=cfg.timezone).sync(conn)
        out.append(("Google Health", google))
    return out


def google_state(cfg: Config, auth_error: str | None) -> dict:
    from healthdash.adapters.google_health import oauth
    from healthdash.adapters.google_health import setup as gsetup
    if not gsetup.configured():
        return {"configured": False, "connected": False, "days_left": None,
                "refresh_expires_at": None, "auth_error": None}
    try:
        tok = gsetup.token_store(cfg).load()
    except ValueError:
        tok = None
    return {"configured": True, **oauth.status(tok), "auth_error": auth_error}


def create_app(cfg: Config, *, syncers: list[tuple[str, Callable]] | None = None,
               today: Callable[[], date] | None = None,
               allowed_hosts: list[str] | None = None, schedule: bool = False,
               stop: Callable[[], None] | None = None) -> FastAPI:
    """schedule: run hourly sync and nightly backup in the background while serving.
    stop: called by POST /api/shutdown (`hd stop`); without it shutdown is refused."""
    sched: dict = {}

    @asynccontextmanager
    async def lifespan(_app):
        if schedule:
            from healthdash.scheduler import Scheduler
            sched["s"] = Scheduler(cfg, run_sync)
            sched["s"].start()
        yield
        if "s" in sched:
            sched["s"].stop()

    app = FastAPI(title="healthdash", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=allowed_hosts or ["127.0.0.1", "localhost"])
    tz = ZoneInfo(cfg.timezone)
    today = today or (lambda: datetime.now(tz).date())
    sync_lock = threading.Lock()
    from healthdash.adapters.google_health import oauth
    from healthdash.adapters.google_health import setup as gsetup
    pending = gsetup.PendingAuth()
    auth = {"error": None}

    def db():
        conn = connect(cfg.paths.db_path)
        migrate(conn)
        return conn

    def run_sync(trigger: str) -> list[dict] | None:
        """Sync every configured source. None if another sync is already running."""
        if not sync_lock.acquire(blocking=False):
            return None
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
                    log.error("%s sync %s failed: %s", trigger, name, e)
                    results.append({"source": name, "ok": False, "errors": [str(e)],
                                    "notes": [], "written": 0})
            conn.close()
            return results
        finally:
            sync_lock.release()

    def schedule_state() -> dict:
        if "s" in sched:
            return {"running": True, **sched["s"].state()}
        from healthdash.scheduler import backup_state
        return {"running": False, **backup_state(cfg)}

    @app.get("/api/dashboard")
    def get_dashboard(period: str | None = None, start: date | None = None,
                      end: date | None = None, cmp: str = "prev",
                      week: date | None = None):
        """period: week, 4w, 12w (default), 6m, 12m, all, y2026, w2026-11-16 or custom
        (with start and end, YYYY-MM-DD). cmp: prev, yoy or none.
        week (older links): any date in a week, same as period=w<date>."""
        if week is not None and period is None:
            period = f"w{week.isoformat()}"
        conn = db()
        try:
            out = dashboard.build(conn, settings.effective(conn, cfg), today(), period,
                                  start, end, cmp)
        except PeriodError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        finally:
            conn.close()
        out["google"] = google_state(cfg, auth["error"])
        out["schedule"] = schedule_state()
        return out

    @app.get("/api/status")
    def get_status():
        """Identifies a running healthdash (hd serve and hd stop use it) and its schedule."""
        conn = db()
        try:
            from healthdash.metrics.load import sync_state
            sync = sync_state(conn)
        finally:
            conn.close()
        last = max((r["last_success_at"] for r in sync if r["last_success_at"]), default=None)
        return {"app": "healthdash", "last_sync_at": last, "schedule": schedule_state()}

    @app.post("/api/shutdown")
    def post_shutdown(x_healthdash: str | None = Header(default=None)):
        if x_healthdash != "1":
            raise HTTPException(403, "missing X-Healthdash header")
        if stop is None:
            raise HTTPException(409, "this server cannot be stopped from here")
        stop()
        return {"stopping": True}

    @app.get("/api/compare")
    def get_compare(a_start: date, a_end: date, b_start: date, b_end: date):
        """Two periods side by side: stats and one row per day for each."""
        conn = db()
        try:
            return compare.build(conn, settings.effective(conn, cfg), today(),
                                 (a_start, a_end), (b_start, b_end))
        except PeriodError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        finally:
            conn.close()

    @app.get("/api/recap")
    def get_recap(period: str | None = None, start: date | None = None,
                  end: date | None = None, cmp: str = "prev"):
        """The Recap tab for a period (same parameters as /api/dashboard)."""
        conn = db()
        try:
            return recap.build(conn, settings.effective(conn, cfg), today(), period, start,
                               end, cmp)
        except PeriodError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        finally:
            conn.close()

    @app.get("/api/correlations")
    def get_correlations(period: str | None = None, start: date | None = None,
                         end: date | None = None, x: str = "steps", y: str = "burn",
                         by: str = "week"):
        """Calories vs weight change, sleep vs training, and any two metrics (x, y; by
        week or day). Period parameters as for /api/dashboard."""
        conn = db()
        try:
            return correlate.build(conn, settings.effective(conn, cfg), today(), period,
                                   start, end, x, y, by)
        except PeriodError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        finally:
            conn.close()

    @app.get("/api/exercises")
    def get_exercises():
        conn = db()
        try:
            eff = settings.effective(conn, cfg)
            return {"exercises": exercises.catalog(conn),
                    "main_lifts": eff.training.main_lifts,
                    "e1rm_max_reps": eff.training.e1rm_max_reps}
        finally:
            conn.close()

    @app.get("/api/exercises/detail")
    def get_exercise_detail(title: list[str] = Query(default=[])):  # noqa: B008
        """Sessions, records and goal for up to 6 exercises (repeat ?title=)."""
        conn = db()
        try:
            return exercises.detail(conn, settings.effective(conn, cfg), title)
        finally:
            conn.close()

    @app.get("/api/strength")
    def get_strength(sex: str | None = None, age: str | None = None,
                     bw: float | None = None, ref: str = "general"):
        """The Strength tab. ref: general (Cooper norms) or competitors (OpenPowerlifting).
        sex (M/F), age (age group of that reference) and bw (kg) override the profile and
        the weight trend for this view only."""
        conn = db()
        try:
            return strength.build(conn, settings.effective(conn, cfg), today(), sex or None,
                                  age or None, bw, ref=ref)
        except strength.StrengthError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        finally:
            conn.close()

    @app.get("/api/settings")
    def get_settings():
        conn = db()
        try:
            return settings.payload(conn, cfg)
        finally:
            conn.close()

    @app.put("/api/settings")
    def put_settings(body: dict,
                     x_healthdash: str | None = Header(default=None)):
        """Body: {"set": {key: value}, "reset": [key]}. Reset = use config.toml again."""
        if x_healthdash != "1":
            raise HTTPException(403, "missing X-Healthdash header")
        set_, reset = body.get("set", {}), body.get("reset", [])
        if not isinstance(set_, dict) or not isinstance(reset, list):
            raise HTTPException(400, "expected {set: {...}, reset: [...]}")
        conn = db()
        try:
            settings.save(conn, cfg, set_, [str(k) for k in reset])
            return settings.payload(conn, cfg)
        except settings.SettingsError as e:
            raise HTTPException(400, str(e)) from None
        finally:
            conn.close()

    @app.get("/oauth/google/start")
    def google_start(request: Request):
        """Starts Google sign-in. Google sends the browser back to / with code and state."""
        try:
            url = pending.start(f"http://127.0.0.1:{request.url.port or 80}/")
        except oauth.OAuthError as e:
            raise HTTPException(400, str(e)) from None
        return RedirectResponse(url, status_code=302)

    @app.post("/api/sync")
    def post_sync(x_healthdash: str | None = Header(default=None)):
        if x_healthdash != "1":
            raise HTTPException(403, "missing X-Healthdash header")
        results = run_sync("manual")
        if results is None:
            raise HTTPException(409, "a sync is already running")
        return {"results": results}

    @app.get("/")
    def index(code: str | None = None, state: str | None = None, error: str | None = None):
        if code or error:   # back from Google sign-in
            try:
                if error:
                    raise oauth.OAuthError(f"Google returned: {error}")
                pending.finish(state or "", code or "", gsetup.token_store(cfg))
                auth["error"] = None
            except oauth.OAuthError as e:
                log.error("Google sign-in failed: %s", e)
                auth["error"] = str(e)
            return RedirectResponse("/", status_code=303)   # drops the code from the URL
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
