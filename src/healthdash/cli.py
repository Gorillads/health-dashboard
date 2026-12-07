"""Command line entry point: `hd ...`."""

from __future__ import annotations

import typer

from healthdash.config import get_secrets, load_config
from healthdash.db import connect, migrate, schema_version
from healthdash.logging_setup import setup_logging

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    import logging

    setup_logging(logging.DEBUG if verbose else logging.INFO)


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
    cfg = load_config()
    conn = connect(cfg.paths.db_path)
    migrate(conn)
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
        typer.echo(f"  {r['source']:15} last ok {r['last_success_at'] or '-'}  "
                   f"error: {r['last_error'] or '-'}")


if __name__ == "__main__":
    app()
