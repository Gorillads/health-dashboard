# healthdash

Personal health and training dashboard that runs locally. It combines Hevy (training),
Health Connect (bodyweight and nutrition logged in MacrosFirst), Google Health (steps,
activity, HR, sleep) and later the MacrosFirst API into one SQLite database, with a
localhost web dashboard on top.

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Skeleton, config, DB and migrations, raw store, tests | done |
| M1 | Hevy adapter (workouts change feed, routines, templates, measurements) | done, verified on real data |
| M2 | Health Connect export import, plus `POST /ingest/hc` for a future Android app | next |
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

## Hevy

Needs Hevy Pro. Create a key on the API key page at https://developers.hevy.com and put it in `.env` as
`HEVY_API_KEY=...`.

```powershell
uv run hd sync hevy            # first run backfills everything, later runs are incremental
uv run hd hevy summary --verify
uv run hd sync hevy --full     # re-read everything (safe to repeat)
```

`hd hevy summary` lists counts and the last 5 workouts (working sets, volume) to compare
with the Hevy app. `--verify` compares the local workout count with Hevy's.

| Stream | Endpoint | Strategy |
|---|---|---|
| Workouts | `GET /v1/workouts/events?since=` | Change feed. Cursor = newest event time, re-read with 10 min overlap. `updated` replaces the workout and its sets, `deleted` removes them. Stale events never overwrite newer data |
| Exercise templates | `GET /v1/exercise_templates` | Full refresh daily, or at once when a workout uses an unknown (new custom) exercise |
| Routines | `GET /v1/routines` | Full refresh |
| Body measurements | `GET /v1/body_measurements` | Full refresh, replaces Hevy's rows. Weight is stored with source `hevy` but is not the source of truth |

Rate limit (developers.hevy.com): 1,000 requests per 5 minutes per IP. A 429 has no
`Retry-After`, so the client waits 30, 60, 120, then 300 s. 5xx and network errors retry
after 1, 2, 4, 8 and 16 s. 401/403 fail at once. A failing stream keeps its cursor and the
others still run. `hd status` shows the last error per stream.

The only file that knows Hevy's HTTP API is `src/healthdash/adapters/hevy/client.py`. The
spec it follows is https://developers.hevy.com/openapi.json.

Muscle groups come from Hevy's templates. Custom exercises often have none (or `other`),
which would leave them out of weekly volume. To fix them:

```powershell
uv run hd hevy muscles-export   # writes data\muscle_overrides.csv with suggestions
notepad data\muscle_overrides.csv
uv run hd hevy muscles-import   # validates everything first; nothing is written on errors
```

The file is separated by `;` (opens in columns in Danish Excel). `secondary_muscles` is
comma separated. Use `exclude` as primary for exercises that should not count as volume
(stretching, mobility). Valid muscles are Hevy's list: abdominals, shoulders, biceps,
triceps, forearms, quadriceps, hamstrings, calves, glutes, abductors, adductors, lats,
upper_back, traps, lower_back, chest, cardio, neck, full_body, other. Rows left without a
primary muscle are skipped. Run the export again at any time to edit existing overrides.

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
