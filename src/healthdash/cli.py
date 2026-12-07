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
app.add_typer(sync_app, name="sync")
app.add_typer(hevy_app, name="hevy")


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
    rows = conn.execute("SELECT * FROM sync_state ORDER BY source").fetchall()
    typer.echo("Sync state:" + ("" if rows else " (no syncs yet)"))
    for r in rows:
        typer.echo(f"  {r['source']:16} last ok {r['last_success_at'] or '-'}  "
                   f"error: {r['last_error'] or '-'}")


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
