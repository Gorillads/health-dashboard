# healthdash

Personal health and training dashboard that runs locally. It combines Hevy (training),
the MacrosFirst API (nutrition, targets, bodyweight) and Google Health (steps, activity, HR,
sleep) into one SQLite database, with a localhost web dashboard on top. Health Connect is
optional (backup data only).

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Skeleton, config, DB and migrations, raw store, tests | done |
| M1 | Hevy adapter (workouts change feed, routines, templates, measurements) | done, verified on real data |
| M2 | MacrosFirst adapter (moved up from M6: personal API access granted) | done, verified on real data |
| M2b | Health Connect via the HC Webhook app (optional: backup steps, sleep, HR) | on hold |
| M3 | Dashboard v1 with rule flags, multi-method TDEE | done |
| M4 | Google Health adapter (steps, calories burned, resting HR, HRV, sleep) | done, needs a check on real data |
| M5 | Hourly scheduler, nightly backup, Windows autostart | |

## Source of truth per metric

Every row is stored with its `source`. The `metric_source` table decides which source wins
per metric, and the `daily_metric_resolved` view only returns the winners.

| Metric | Source |
|---|---|
| Workouts, sets, exercise templates, routines | Hevy |
| `weight_kg` | MacrosFirst |
| `kcal_in`, `protein_g`, `carbs_g`, `fat_g`, `fiber_g`, `water_ml` | MacrosFirst |
| `kcal_target`, `protein_target_g`, `carbs_target_g`, `fat_target_g` | MacrosFirst (the day's goal) |
| `expenditure_kcal` | MacrosFirst (its own TDEE estimate) |
| `steps`, `kcal_out`, `active_kcal`, `resting_hr`, `hrv_ms`, `sleep_min` | Google Health |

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

## MacrosFirst

Create a personal access token at https://app.macrosfirst.com/personal-access-tokens and put
it in `.env` as `MACROSFIRST_API_KEY=...`.

```powershell
uv run hd sync macrosfirst          # first run walks back through all history
uv run hd macrosfirst summary       # last 7 days, to compare with the app
uv run hd sync macrosfirst --full   # re-read everything (safe to repeat)
```

| Data | Endpoint | Strategy |
|---|---|---|
| Intake, weight, water, the day's target | `GET /v1/days` (max 62 days a call) | No change feed and past days can change, so each sync re-reads the last 14 days up to today and replaces MacrosFirst's rows for exactly those dates |
| Expenditure estimate | `GET /v1/summary/days` | Same window |
| Nutritional plan (mode, goal, rate, weekly targets) | `GET /v1/nutritional-plan/` | Latest copy each sync |

A day with no food logged comes back as zeros. It is stored without intake values, so it
does not count as a day of eating nothing. The first sync walks back in 62-day windows until
it finds two empty windows in a row (at most 5 years).

The client is read-only on purpose. The API can also change goals and plans, and setting a
plan's targets would switch an Autopilot plan to Manual. Spec:
https://my.macrosfirst.com/openapi.json.

## Dashboard (M3)

```powershell
uv run hd serve
```

Opens http://127.0.0.1:8765 in your browser. Stop it with Ctrl+C. Options: `--port 8766`,
`--no-browser`.

* Listens on 127.0.0.1 only, so nothing outside your PC can reach it. Requests with any
  other Host header are refused (protects against DNS rebinding).
* **Sync now** runs every source that has a key in `.env`. Only one sync runs at a time.
* d3 is stored in the repo (`web/static/vendor`), so the page works offline.
* The page reads only from the local database; it never calls Hevy or MacrosFirst itself.

| Panel | Shows |
|---|---|
| Rule flags | Calories, protein, weight rate, strength progress, weekly volume; complete days only |
| Bodyweight | Daily weigh-ins and the smoothed trend, last 120 days |
| Calories vs TDEE | Weekly average intake against the primary TDEE estimate and the MacrosFirst target |
| Weekly weight change | Trend change per week as % of bodyweight, with the target band |
| TDEE by method | See below |
| Hard sets per muscle | Last full week, against `volume_band` in `config.toml` |
| Estimated 1RM | Best weekly e1RM for `[training.main_lifts]` |
| Macros per week | Protein, carbs and fat as kcal, stacked, against the calorie target |
| Protein per kg | Daily g/kg of trend weight, 7-day average and target |
| Calories by weekday | Average intake per weekday over the last 8 weeks, against target |
| Fiber and water | Weekly averages |
| Logging consistency | Days per week with food logged, a weigh-in and a workout (16 weeks) |
| Sessions per week | Workouts per week, with duration and sets on hover (26 weeks) |
| Weekly tonnage | kg × reps over working sets (26 weeks) |
| Hard sets heatmap | Sets per muscle per week for 12 weeks; out-of-band cells outlined |
| Rep ranges | Working sets in 1-5, 6-10, 11-15 and 16+ reps (12 weeks) |
| Recent PRs | New best e1RM per exercise in the last 8 weeks |
| Body measurements | Hevy measurements other than weight, one small chart each |
| Steps, Sleep | Weekly averages from Google Health |
| Resting heart rate and HRV | Daily values and 7-day averages, last 120 days |
| Data sources | Last successful sync and last error per stream |

The bodyweight chart has a 120 d / 1 y / All switch.

**Week picker.** Under the title, choose any past week (or step with ‹ ›). The whole page then
shows what it would have shown at the end of that Sunday: KPIs, rule flags, hard sets, PRs and
every chart stop at that week, and later data is left out. "Back to this week" returns to the
live view. The chosen week is kept in the address (`#week=2026-11-23`), so reload and the
browser's back button work. API: `GET /api/dashboard?week=YYYY-MM-DD`.

## Google Health (M4)

Reads steps, total and active calories burned, resting heart rate, HRV and sleep from your
Fitbit / Pixel Watch through the Google Health API (v4). Read-only scopes only:

| Scope | Used for |
|---|---|
| `googlehealth.activity_and_fitness.readonly` | steps, total calories, active calories |
| `googlehealth.health_metrics_and_measurements.readonly` | resting heart rate, HRV |
| `googlehealth.sleep.readonly` | sleep |

### One-time Google Cloud setup (about 10 minutes)

1. Go to https://console.cloud.google.com, sign in with the Google account your watch uses,
   and create a project (for example `healthdash`).
2. **APIs & Services > Library**: search "Google Health API" and click **Enable**.
3. **Google Auth Platform > Branding**: app name `healthdash`, your email as support and
   developer contact. Save.
4. **Audience**: User type **External**. Under **Test users** add your own Google address.
5. **Data Access > Add or remove scopes**: filter on "Google Health API" and tick the three
   `.readonly` scopes in the table above. Update, then Save.
6. **Clients > Create client**: application type **Desktop app**, name `healthdash`.
   Download the JSON and save it outside the repo, e.g.
   `C:\Users\<you>\healthdash-secrets\google_client.json`.
7. Put that path in `.env`: `GOOGLE_OAUTH_CLIENT_FILE=C:\Users\<you>\healthdash-secrets\google_client.json`
8. Sign in and sync:

```powershell
uv run hd google auth        # browser opens; choose your account, tick all boxes
uv run hd sync google        # first run reads the last 365 days
uv run hd google summary     # compare a few complete days with the Fitbit app
```

Google shows "Google hasn't verified this app": expected for a personal project. Click
**Continue**. The app only talks to Google and your own PC.

### Sign-in lasts 7 days in Testing mode

While the project's publishing status is **Testing**, Google ends the sign-in after 7 days
(`refresh_token_expires_in` = 604,799 s). The dashboard then shows **Reconnect Google**; one
click and your consent renews it for another 7 days. `hd status` shows the days left.

Alternative: on the **Audience** page, click **Publish app** (status "In production") without
submitting for verification. Unverified apps are capped at 100 users, which is fine for one,
and Google's 7-day limit applies to Testing status only. If Google refuses or the sign-in
still expires after 7 days, go back to Testing and use Reconnect.

### What gets stored

* Token: `data/google_token.json` (git-ignored). Contains the refresh token: never share it.
  `hd google disconnect` deletes it; revoke fully at https://myaccount.google.com/permissions.
* Each sync re-reads the last 7 days (watch syncs and sleep processing arrive late).
* Days with fewer than 1,000 steps count as "watch not worn" for the wearable TDEE and the
  weekly step average.

## TDEE estimates

Shown side by side for 14, 28 and 56-day windows, each with how many logged days and
weigh-ins it rests on. Today is left out (still being logged).

| Method | How | Needs |
|---|---|---|
| Trend slope (**primary**, used by the rules) | Average intake minus the slope of a line fitted through trend weight, times 7,700 kcal/kg | Logs and weigh-ins |
| Endpoints | Average intake minus (trend at end minus trend at start) x 7,700 / days | Logs and weigh-ins |
| Formula | Mifflin-St Jeor BMR x activity factor | `[profile]` in `config.toml` |
| Wearable | Average total calories burned (Google Health) on days the watch was worn; needs half the window worn | Google Health |
| MacrosFirst | The app's own estimate, when it gives one (not on a Manual plan) | MacrosFirst |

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
  metrics/             pure calculations (calc.py), DB queries (load.py), page data (dashboard.py)
  web/                 FastAPI app and the static page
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
