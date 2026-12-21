"""Command line entry point: `hd ...`."""

from __future__ import annotations

import logging

import typer

from healthdash.config import get_secrets, load_config
from healthdash.db import connect, migrate, schema_version
from healthdash.logging_setup import setup_logging

app = typer.Typer(no_args_is_help=True, add_completion=False)
sync_app = typer.Typer(no_args_is_help=True, help="Fetch data from a source.")
hevy_app = typer.Typer(no_args_is_help=True, help="Inspect Hevy data.")
mf_app = typer.Typer(no_args_is_help=True, help="Inspect MacrosFirst data.")
app.add_typer(sync_app, name="sync")
app.add_typer(hevy_app, name="hevy")
app.add_typer(mf_app, name="macrosfirst")
google_app = typer.Typer(no_args_is_help=True, help="Google Health sign-in and data.")
app.add_typer(google_app, name="google")


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    setup_logging(logging.DEBUG if verbose else logging.INFO)


def _db():
    cfg = load_config()
    conn = connect(cfg.paths.db_path)
    migrate(conn)
    return cfg, conn


def _hevy_client():
    from healthdash.adapters.hevy.client import HevyClient

    key = get_secrets().hevy_api_key
    if key is None or not key.get_secret_value():
        typer.echo("HEVY_API_KEY is not set. Add it to .env (see .env.example).", err=True)
        raise typer.Exit(2)
    return HevyClient(key.get_secret_value())


def _mf_client():
    from healthdash.adapters.macrosfirst.client import MacrosFirstClient

    key = get_secrets().macrosfirst_api_key
    if key is None or not key.get_secret_value():
        typer.echo("MACROSFIRST_API_KEY is not set. Add it to .env (see .env.example).", err=True)
        raise typer.Exit(2)
    return MacrosFirstClient(key.get_secret_value())


@app.command("init-db")
def init_db() -> None:
    """Create the database (if missing) and apply pending migrations."""
    cfg = load_config()
    conn = connect(cfg.paths.db_path)
    applied = migrate(conn)
    typer.echo(f"DB: {cfg.paths.db_path}  schema v{schema_version(conn)}  "
               f"applied: {', '.join(applied) or 'none'}")


@app.command()
def status() -> None:
    """Show DB state, sync state per source, and which secrets are configured (never values)."""
    cfg, conn = _db()
    s = get_secrets()
    typer.echo(f"DB: {cfg.paths.db_path}  schema v{schema_version(conn)}")
    typer.echo("Secrets configured:")
    for name, val in [("HEVY_API_KEY", s.hevy_api_key),
                      ("GOOGLE_OAUTH_CLIENT_FILE", s.google_oauth_client_file),
                      ("MACROSFIRST_API_KEY", s.macrosfirst_api_key)]:
        typer.echo(f"  {name:26} {'yes' if val else 'no'}")
    if s.google_oauth_client_file:
        typer.echo(f"  {'Google sign-in':26} {_google_status_text(cfg)}")
    from healthdash import backup
    last = backup.latest(cfg.paths.backups)
    typer.echo(f"Backups: {len(backup.backups(cfg.paths.backups))} in {cfg.paths.backups}, "
               f"newest {last.name if last else 'none'}")
    rows = conn.execute("SELECT * FROM sync_state ORDER BY source").fetchall()
    typer.echo("Sync state:" + ("" if rows else " (no syncs yet)"))
    for r in rows:
        typer.echo(f"  {r['source']:16} last ok {r['last_success_at'] or '-'}  "
                   f"error: {r['last_error'] or '-'}")


@app.command()
def check() -> None:
    """Run every dashboard calculation on your data and report problems. Prints counts and
    pass/fail only (no health values, no secrets), so the output is safe to share."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from healthdash import selfcheck

    cfg, conn = _db()
    today = datetime.now(ZoneInfo(cfg.timezone)).date()
    typer.echo(f"healthdash check, {today}, schema v{schema_version(conn)}\n")
    cov = selfcheck.coverage(conn, today)
    typer.echo(f"Data from {cov['first_date'] or '(none)'}. Days with data (all / last 28):")
    for m, v in cov["metrics"].items():
        typer.echo(f"  {m:12} {v['days']:6} / {v['last_28']:2}   source: {v['source']}")
    w = cov["workouts"]
    typer.echo(f"  {'workouts':12} {w['total']:6} / {w['last_28']:2}   "
               f"without end time: {w['no_end_time']}\n")
    results = selfcheck.checks(conn, cfg, today)
    bad = [r for r in results if not r["ok"]]
    typer.echo(f"Calculations: {len(results) - len(bad)} of {len(results)} passed")
    for r in results:
        mark = "ok  " if r["ok"] else "FAIL"
        slow = "  (slow)" if r["ms"] > 2000 else ""
        typer.echo(f"  {mark} {r['check']:40} {r['ms']:6} ms{slow}")
        if r["error"]:
            typer.echo(f"       {r['error']}")
    notes = selfcheck.notes(conn, cfg, today)
    typer.echo("\nNotes:" + ("" if notes else " none"))
    for n in notes:
        typer.echo(f"  - {n}")
    conn.close()
    if bad:
        raise typer.Exit(1)


@sync_app.command("hevy")
def sync_hevy(full: bool = typer.Option(False, "--full", help="Re-read everything from Hevy.")
              ) -> None:
    """Sync workouts (change feed), exercise templates, routines and body measurements."""
    from healthdash.adapters.hevy.sync import HevyAdapter

    cfg, conn = _db()
    with _hevy_client() as client:
        res = HevyAdapter(client, tz=cfg.timezone).sync(conn, full=full)
        typer.echo(f"Hevy: {res.upserted} workouts written, {res.deleted} deleted, "
                   f"{res.raw_new} new raw records, {client.requests_made} requests")
    for n in res.notes:
        typer.echo(f"  {n}")
    for e in res.errors:
        typer.echo(f"  ERROR {e}", err=True)
    if res.errors:
        raise typer.Exit(1)


@hevy_app.command("summary")
def hevy_summary(
    verify: bool = typer.Option(False, "--verify",
                                help="Compare the workout count with Hevy (1 API call)."),
) -> None:
    """Counts and recent workouts, to compare against the Hevy app."""
    from healthdash.adapters.hevy import muscles
    from healthdash.adapters.hevy.sync import unknown_template_ids

    _, conn = _db()
    q = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    n_workouts = q("SELECT COUNT(*) FROM workout WHERE source = 'hevy'")
    typer.echo(f"Workouts:          {n_workouts}")
    typer.echo(f"  first / last:    {q('SELECT MIN(local_date) FROM workout') or '-'} / "
               f"{q('SELECT MAX(local_date) FROM workout') or '-'}")
    typer.echo(f"Exercises logged:  {q('SELECT COUNT(*) FROM workout_exercise')}")
    n_warm = q("SELECT COUNT(*) FROM workout_set WHERE set_type = 'warmup'")
    typer.echo(f"Sets:              {q('SELECT COUNT(*) FROM workout_set')} ({n_warm} warm-up)")
    typer.echo(f"Templates:         {q('SELECT COUNT(*) FROM exercise_template')} "
               f"({q('SELECT COUNT(*) FROM exercise_template WHERE is_custom = 1')} custom)")
    n_linked = q("SELECT COUNT(*) FROM workout WHERE routine_id IS NOT NULL")
    typer.echo(f"Routines:          {q('SELECT COUNT(*) FROM routine')} "
               f"({n_linked} workouts started from a routine)")
    n_body = q("SELECT COUNT(DISTINCT date) FROM body_measurement WHERE source = 'hevy'")
    typer.echo(f"Body measurements: {n_body} dates")

    typer.echo("\nLast 5 workouts (compare with the Hevy app):")
    for r in conn.execute(
        """SELECT w.local_date, w.title,
                  (SELECT COUNT(*) FROM workout_exercise e WHERE e.workout_id = w.id) AS ex,
                  (SELECT COUNT(*) FROM workout_set s WHERE s.workout_id = w.id
                     AND s.set_type != 'warmup') AS sets,
                  (SELECT ROUND(SUM(COALESCE(s.weight_kg, 0) * COALESCE(s.reps, 0)))
                     FROM workout_set s WHERE s.workout_id = w.id) AS vol
           FROM workout w ORDER BY w.start_time DESC LIMIT 5"""):
        typer.echo(f"  {r['local_date']}  {(r['title'] or '')[:32]:32}  {r['ex']:>2} exercises  "
                   f"{r['sets']:>3} working sets  {int(r['vol'] or 0):>7,} kg volume")

    unmapped = muscles.unmapped(conn)
    missing = unknown_template_ids(conn)
    if unmapped or missing:
        typer.echo("\nNeeds attention:")
        for r in unmapped:
            typer.echo(f"  no muscle group: {r['title']}")
        if unmapped:
            typer.echo("  -> fix with: uv run hd hevy muscles-export")
        if missing:
            typer.echo(f"  {len(missing)} template id(s) used in workouts but not fetched")

    if verify:
        with _hevy_client() as client:
            remote = client.workout_count()
        ok = remote == n_workouts
        typer.echo(f"\nHevy reports {remote} workouts; local {n_workouts}: "
                   f"{'MATCH' if ok else 'MISMATCH'}")
        if not ok:
            raise typer.Exit(1)


@sync_app.command("macrosfirst")
def sync_macrosfirst(
    full: bool = typer.Option(False, "--full", help="Re-read all history from MacrosFirst."),
) -> None:
    """Sync daily intake, targets, weight, expenditure and the nutritional plan."""
    from healthdash.adapters.macrosfirst.sync import MacrosFirstAdapter

    cfg, conn = _db()
    with _mf_client() as client:
        res = MacrosFirstAdapter(client, tz=cfg.timezone).sync(conn, full=full)
        typer.echo(f"MacrosFirst: {res.upserted} daily values written, {res.raw_new} new raw "
                   f"records, {client.requests_made} requests")
    for n in res.notes:
        typer.echo(f"  {n}")
    for e in res.errors:
        typer.echo(f"  ERROR {e}", err=True)
    if res.errors:
        raise typer.Exit(1)


@mf_app.command("summary")
def macrosfirst_summary(days: int = typer.Option(7, help="How many recent days to list.")
                        ) -> None:
    """Recent days as stored locally, to compare against the MacrosFirst app."""
    _, conn = _db()
    def agg(fn: str, metric: str):
        return conn.execute(f"SELECT {fn} FROM daily_metric WHERE source = 'macrosfirst' "
                            "AND metric = ?", (metric,)).fetchone()[0]

    typer.echo(f"Days with food logged: {agg('COUNT(*)', 'kcal_in')}")
    typer.echo(f"Days with a weigh-in:  {agg('COUNT(*)', 'weight_kg')}")
    typer.echo(f"First / last logged:   {agg('MIN(date)', 'kcal_in') or '-'} / "
               f"{agg('MAX(date)', 'kcal_in') or '-'}")
    plan = conn.execute("SELECT * FROM nutrition_plan WHERE id = 1").fetchone()
    if plan:
        typer.echo(f"Plan: {plan['mode']}, goal {plan['weight_goal']}, "
                   f"{plan['weekly_rate_pct']} %/wk, target weight {plan['target_weight_kg']} kg")

    rows = conn.execute(
        """SELECT date,
             MAX(CASE WHEN metric='kcal_in' THEN value END) kcal,
             MAX(CASE WHEN metric='protein_g' THEN value END) p,
             MAX(CASE WHEN metric='carbs_g' THEN value END) c,
             MAX(CASE WHEN metric='fat_g' THEN value END) f,
             MAX(CASE WHEN metric='kcal_target' THEN value END) kt,
             MAX(CASE WHEN metric='protein_target_g' THEN value END) pt,
             MAX(CASE WHEN metric='weight_kg' THEN value END) w,
             MAX(CASE WHEN metric='expenditure_kcal' THEN value END) e
           FROM daily_metric WHERE source = 'macrosfirst'
           GROUP BY date ORDER BY date DESC LIMIT ?""", (days,)).fetchall()
    fmt = lambda v, d=0: "-" if v is None else f"{v:,.{d}f}"
    typer.echo(f"\nLast {days} days (compare with the MacrosFirst app):")
    typer.echo(f"  {'date':10}  {'kcal':>6} {'target':>6}  {'P':>4} {'C':>4} {'F':>4}  "
               f"{'P target':>8}  {'weight':>6}  {'expend.':>7}")
    for r in rows:
        typer.echo(f"  {r['date']:10}  {fmt(r['kcal']):>6} {fmt(r['kt']):>6}  {fmt(r['p']):>4} "
                   f"{fmt(r['c']):>4} {fmt(r['f']):>4}  {fmt(r['pt']):>8}  {fmt(r['w'], 1):>6}  "
                   f"{fmt(r['e']):>7}")


DEFAULT_PORT = 8765


def _running(port: int) -> dict | None:
    """Status of a healthdash server already on 127.0.0.1:port, else None."""
    import httpx

    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/status", timeout=2.0)
        body = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        return None
    return body if body.get("app") == "healthdash" else None


@app.command()
def serve(
    port: int = typer.Option(DEFAULT_PORT, help="Port on 127.0.0.1."),
    browser: bool = typer.Option(True, "--browser/--no-browser", help="Open the dashboard."),
    schedule: bool = typer.Option(True, "--schedule/--no-schedule",
                                  help="Hourly sync and nightly backup while running."),
    background: bool = typer.Option(False, "--background",
                                    help="No console: log to data/healthdash.log (autostart)."),
) -> None:
    """Run the dashboard on http://127.0.0.1:PORT (only reachable from this PC)."""
    import sys
    import threading
    import webbrowser

    import uvicorn

    from healthdash.web.app import create_app

    cfg, conn = _db()
    conn.close()
    url = f"http://127.0.0.1:{port}/"
    if background:
        browser = False
        setup_logging(logging.INFO, file=cfg.paths.log_path)
        # pythonw has no console; anything printed must not crash the server.
        import os
        sink = open(os.devnull, "w")  # noqa: SIM115 - lives as long as the process
        sys.stdout = sys.stdout or sink
        sys.stderr = sys.stderr or sink
    if _running(port):
        if not background:
            typer.echo(f"Already running: {url}")
            if browser:
                webbrowser.open(url)
        return
    if not background:
        sched = (f"sync every {cfg.schedule.sync_every_minutes} min, backup daily"
                 if schedule and cfg.schedule.sync_every_minutes else "no automatic sync")
        typer.echo(f"Dashboard: {url}  ({sched}; Ctrl+C to stop)")
    if browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    holder: dict = {}

    def stop() -> None:
        holder["server"].should_exit = True

    web = create_app(cfg, schedule=schedule, stop=stop)
    server = uvicorn.Server(uvicorn.Config(web, host="127.0.0.1", port=port,
                                           log_level="warning", log_config=None))
    holder["server"] = server
    logging.getLogger(__name__).info("server started on %s", url)
    server.run()


@app.command()
def start(port: int = typer.Option(DEFAULT_PORT, help="Port on 127.0.0.1.")) -> None:
    """Start the dashboard in the background (no window) and keep it running after you
    close this terminal. Stop it with: uv run hd stop"""
    import time
    from pathlib import Path

    from healthdash import autostart

    url = f"http://127.0.0.1:{port}/"
    if _running(port):
        typer.echo(f"Already running: {url}")
        return
    if port != DEFAULT_PORT:
        typer.echo("hd start always uses port 8765; use hd serve --port for others.", err=True)
        raise typer.Exit(2)
    autostart.start_background(Path.cwd())
    for _ in range(40):
        time.sleep(0.5)
        if _running(port):
            typer.echo(f"Running in the background: {url}")
            return
    cfg = load_config()
    typer.echo(f"Did not start within 20 s. See {cfg.paths.log_path}", err=True)
    raise typer.Exit(1)


@app.command()
def stop(port: int = typer.Option(DEFAULT_PORT, help="Port on 127.0.0.1.")) -> None:
    """Stop a running dashboard (started by hd start, autostart or hd serve)."""
    import time

    import httpx

    if not _running(port):
        typer.echo("Not running.")
        return
    try:
        httpx.post(f"http://127.0.0.1:{port}/api/shutdown", headers={"X-Healthdash": "1"},
                   timeout=5.0).raise_for_status()
    except httpx.HTTPError as e:
        typer.echo(f"Could not stop it: {e}", err=True)
        raise typer.Exit(1) from None
    for _ in range(20):
        time.sleep(0.5)
        if not _running(port):
            typer.echo("Stopped.")
            return
    typer.echo("Asked it to stop, but it is still answering.", err=True)
    raise typer.Exit(1)


@app.command("backup")
def backup_cmd(list_: bool = typer.Option(False, "--list", help="List backups only.")) -> None:
    """Back up the database now (same as the nightly backup) and keep the newest N."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from healthdash import backup

    cfg = load_config()
    folder = cfg.paths.backups
    if not list_:
        try:
            p = backup.make(cfg.paths.db_path, folder, datetime.now(ZoneInfo(cfg.timezone)),
                            cfg.schedule.backup_keep)
        except backup.BackupError as e:
            typer.echo(f"ERROR {e}", err=True)
            raise typer.Exit(1) from None
        typer.echo(f"Backup written: {p}")
    files = backup.backups(folder)
    typer.echo(f"{len(files)} backups in {folder.resolve()}"
               + (f" (newest {cfg.schedule.backup_keep} kept)" if cfg.schedule.backup_keep else ""))
    if list_:
        for f in reversed(files):
            typer.echo(f"  {f.name}  {f.stat().st_size / 1e6:.1f} MB")


autostart_app = typer.Typer(no_args_is_help=True,
                            help="Start the dashboard hidden when you log in to Windows.")
app.add_typer(autostart_app, name="autostart")


@autostart_app.command("install")
def autostart_install() -> None:
    """Add a shortcut to your Startup folder and start the server now. Run it from the
    health-dashboard folder."""
    from pathlib import Path

    from healthdash import autostart

    try:
        link = autostart.install(Path.cwd())
    except autostart.AutostartError as e:
        typer.echo(f"ERROR {e}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Autostart on: {link}")
    typer.echo("The dashboard now starts hidden each time you log in.")
    start(DEFAULT_PORT)


@autostart_app.command("remove")
def autostart_remove() -> None:
    """Remove the Startup shortcut. A running server keeps running (hd stop ends it)."""
    from healthdash import autostart

    try:
        gone = autostart.remove()
    except autostart.AutostartError as e:
        typer.echo(f"ERROR {e}", err=True)
        raise typer.Exit(1) from None
    typer.echo("Autostart off." if gone else "Autostart was not on.")


@autostart_app.command("status")
def autostart_status() -> None:
    """Whether autostart is on and the server is running."""
    from healthdash import autostart

    on = autostart.supported() and autostart.link_path().exists()
    typer.echo(f"Autostart: {'on' if on else 'off'}")
    st = _running(DEFAULT_PORT)
    typer.echo(f"Server: {'running on http://127.0.0.1:8765/' if st else 'not running'}")
    if st:
        sc = st["schedule"]
        if sc.get("running") and sc.get("next_sync_at"):
            typer.echo(f"Next sync: {sc['next_sync_at']}")
        typer.echo(f"Last backup: {sc.get('last_backup') or 'none yet'}")


OVERRIDES_CSV = "muscle_overrides.csv"


@hevy_app.command("muscles-export")
def muscles_export() -> None:
    """Write exercises without a muscle group (with suggestions) to a CSV for review."""
    from healthdash.adapters.hevy import muscles

    cfg, conn = _db()
    path = cfg.paths.data_dir / OVERRIDES_CSV
    n = muscles.export_csv(conn, path)
    typer.echo(f"Wrote {n} exercises to {path}")
    typer.echo("Check primary_muscle and secondary_muscles (comma separated), then run:")
    typer.echo("  uv run hd hevy muscles-import")


@hevy_app.command("muscles-import")
def muscles_import() -> None:
    """Load the reviewed CSV into the muscle overrides. Rows without primary_muscle are skipped."""
    from healthdash.adapters.hevy import muscles

    cfg, conn = _db()
    path = cfg.paths.data_dir / OVERRIDES_CSV
    if not path.exists():
        typer.echo(f"{path} not found. Run: uv run hd hevy muscles-export", err=True)
        raise typer.Exit(2)
    try:
        n = muscles.import_csv(conn, path)
    except muscles.OverrideError as e:
        typer.echo(f"Nothing imported. Fix these lines:\n{e}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Imported {n} overrides. Still unmapped: {len(muscles.unmapped(conn))}")


if __name__ == "__main__":
    app()


# ---- Google Health ---------------------------------------------------------------------------
def _google_status_text(cfg) -> str:
    from healthdash.adapters.google_health import oauth
    from healthdash.adapters.google_health.setup import token_store

    st = oauth.status(token_store(cfg).load())
    if not st["connected"]:
        return "expired, run: uv run hd google auth" if st["refresh_expires_at"] \
            else "not connected, run: uv run hd google auth"
    if st["days_left"] is None:
        return "connected (no expiry)"
    return f"connected, sign-in valid {st['days_left']:.1f} more days"


@google_app.command("auth")
def google_auth(browser: bool = typer.Option(True, "--browser/--no-browser")) -> None:
    """Sign in to Google in your browser and store the token in data/ (git-ignored)."""
    from healthdash.adapters.google_health import oauth
    from healthdash.adapters.google_health.setup import run_loopback_auth

    cfg, _ = _db()
    try:
        tok = run_loopback_auth(cfg, open_browser=browser)
    except oauth.OAuthError as e:
        typer.echo(f"ERROR {e}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Google: {_google_status_text(cfg)}")
    if tok.get("missing_scopes"):
        typer.echo("Not granted (tick every box on the consent screen to get this data): "
                   + ", ".join(tok["missing_scopes"]))


@google_app.command("status")
def google_status() -> None:
    """Whether Google is connected and how long the sign-in lasts (never token values)."""
    cfg, _ = _db()
    typer.echo(f"Google: {_google_status_text(cfg)}")


@google_app.command("disconnect")
def google_disconnect() -> None:
    """Delete the stored Google token. Also remove access at myaccount.google.com/permissions."""
    from healthdash.adapters.google_health.setup import token_store

    cfg, _ = _db()
    token_store(cfg).delete()
    typer.echo("Token deleted. To revoke access fully: myaccount.google.com/permissions")


@sync_app.command("google")
def sync_google(full: bool = typer.Option(False, "--full",
                                          help="Re-read the last 365 days from Google Health.")
                ) -> None:
    """Sync steps, calories burned, resting heart rate, HRV and sleep."""
    from healthdash.adapters.google_health import oauth
    from healthdash.adapters.google_health.client import GoogleHealthClient
    from healthdash.adapters.google_health.setup import manager
    from healthdash.adapters.google_health.sync import GoogleHealthAdapter

    cfg, conn = _db()
    try:
        tm = manager(cfg)
    except oauth.OAuthError as e:
        typer.echo(f"ERROR {e}", err=True)
        raise typer.Exit(2) from None
    with GoogleHealthClient(tm.access_token) as client:
        res = GoogleHealthAdapter(client, tz=cfg.timezone).sync(conn, full=full)
        typer.echo(f"Google Health: {res.upserted} daily values written, {res.raw_new} new raw "
                   f"payloads, {client.requests_made} requests")
    for n in res.notes:
        typer.echo(f"  {n}")
    for e in res.errors:
        typer.echo(f"  ERROR {e}", err=True)
    if res.errors:
        raise typer.Exit(1)


@google_app.command("probe")
def google_probe() -> None:
    """Why sleep, resting HR or HRV are empty: granted access and what Google returns.
    Prints dates and counts only, never health values or tokens."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from healthdash.adapters.google_health import oauth, probe
    from healthdash.adapters.google_health.client import GoogleHealthClient
    from healthdash.adapters.google_health.setup import manager, token_store

    cfg, _ = _db()
    typer.echo(f"Google: {_google_status_text(cfg)}")
    typer.echo("\nAccess granted at sign-in:")
    for name, ok in probe.scope_report(token_store(cfg).load()):
        typer.echo(f"  {name:36} {'unknown' if ok is None else 'yes' if ok else 'NO'}")
    try:
        tm = manager(cfg)
    except oauth.OAuthError as e:
        typer.echo(f"ERROR {e}", err=True)
        raise typer.Exit(2) from None
    today = datetime.now(ZoneInfo(cfg.timezone)).date()
    typer.echo(f"\nNewest {probe.SAMPLE} records per type (last 30 days / no date filter):")
    with GoogleHealthClient(tm.access_token) as client:
        for r in probe.run(client, today):
            typer.echo(f"  {r['type']}")
            typer.echo(f"    last 30 days    {probe.describe(r['filtered'])}")
            typer.echo(f"    no date filter  {probe.describe(r['unfiltered'])}")


@google_app.command("summary")
def google_summary(days: int = typer.Option(14, "--days")) -> None:
    """Recent daily values, to compare with the Fitbit / Google Health app."""
    _, conn = _db()
    metrics = ("steps", "kcal_out", "active_kcal", "resting_hr", "hrv_ms", "sleep_min")
    rows = conn.execute(
        f"""SELECT date, metric, value FROM daily_metric WHERE source = 'google_health'
            AND metric IN ({",".join("?" * len(metrics))}) ORDER BY date DESC""",
        metrics).fetchall()
    by: dict[str, dict] = {}
    for r in rows:
        by.setdefault(r["date"], {})[r["metric"]] = r["value"]
    if not by:
        typer.echo("No Google Health data yet. Run: uv run hd sync google")
        return
    first = min(by)
    typer.echo(f"Days with data: {len(by)} (first {first})")
    typer.echo(f"\n{'date':10} {'steps':>7} {'kcal out':>8} {'active':>7} {'RHR':>4} "
               f"{'HRV':>5} {'sleep':>6}")

    def f(v, w, fmt="{:.0f}"):
        return (fmt.format(v) if v is not None else "-").rjust(w)
    for d in sorted(by, reverse=True)[:days]:
        m = by[d]
        sl = m.get("sleep_min")
        typer.echo(f"{d:10} {f(m.get('steps'), 7)} {f(m.get('kcal_out'), 8)} "
                   f"{f(m.get('active_kcal'), 7)} {f(m.get('resting_hr'), 4)} "
                   f"{f(m.get('hrv_ms'), 5)} "
                   f"{(f'{int(sl // 60)}h{int(sl % 60):02d}' if sl else '-').rjust(6)}")
    typer.echo("\nToday is still running; compare complete days with the app.")
