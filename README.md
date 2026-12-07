# healthdash

Personal health and training dashboard that runs locally. It combines Hevy (training),
Health Connect (bodyweight and nutrition logged in MacrosFirst), Google Health (steps,
activity, HR, sleep) and later the MacrosFirst API into one SQLite database, with a
localhost web dashboard on top.

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Skeleton, config, DB and migrations, raw store, tests | done |
| M1 | Hevy adapter (workouts change feed, routines, templates, measurements) | next |
| M2 | Health Connect export import, plus `POST /ingest/hc` for a future Android app | |
| M3 | Dashboard v1 with rule flags | |
| M4 | Google Health OAuth adapter | |
| M5 | Hourly scheduler, nightly backup, Windows autostart | |
| M6 | MacrosFirst API adapter (once access is granted) | |

## Source of truth per metric

Every row is stored with its `source`. The `metric_source` table decides which source wins
per metric, and the `daily_metric_resolved` view only returns the winners.

| Metric | Source |
|---|---|
| Workouts, sets, exercise templates, routines | Hevy |
| `weight_kg` | Health Connect (logged in MacrosFirst) |
| `kcal_in`, `protein_g`, `carbs_g`, `fat_g` | Health Connect (logged in MacrosFirst) |
| `steps`, `active_kcal`, `resting_hr`, `sleep_min` | Google Health |

To change one: `UPDATE metric_source SET source = 'macrosfirst' WHERE metric = 'kcal_in';`

## Setup (Windows)

Prerequisites: Git and [uv](https://docs.astral.sh/uv/) (`winget install astral-sh.uv`).
uv installs a suitable Python automatically.

```powershell
git clone https://github.com/Gorillads/health-dashboard.git
cd health-dashboard
uv sync
copy .env.example .env            # then edit .env in a text editor
copy config.example.toml config.toml
uv run hd init-db
uv run hd status
```

`hd status` shows which secrets are configured (yes/no), never their values.

## Secrets

* Secrets live only in `.env`, which is git-ignored. Non-secret settings go in `config.toml`,
  which is also git-ignored.
* Registered secret values are replaced by `***` in every log line, including tracebacks.
* OAuth tokens (M4) are stored under `data/`, which is git-ignored.

## Layout

```
src/healthdash/
  config.py            .env secrets + config.toml settings
  logging_setup.py     logging with secret redaction
  cli.py               `hd` command
  db/                  connection, migrations (PRAGMA user_version), raw payload store
  adapters/            one package per source (base.py defines the contract)
tests/                 pytest; fixtures are synthetic or anonymised, never real exports
```

## Development

```bash
uv run pytest
uv run ruff check .
```

Every API response and imported record is stored in `raw_payload` first (deduplicated by
content hash), then normalized. If parsing changes, data can be re-normalized from raw
without fetching it again.
