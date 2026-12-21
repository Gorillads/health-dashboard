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
| V1 | Redesign: tabs, period picker, compare-to, week strip, tiles with sparklines | done |
| V2 | Overview: shared timeline, goal weight with ETA, weekly targets, strength goals | done |
| Settings | Settings tab: goals, targets, lifts, profile edited in the app | done |
| V3 | Compare tab (A/B periods, metrics over time, exercises side by side), exercise view on Training | done |
| V4 | Recap tab: big numbers, calendar heatmap, month by month, top exercises, strength, patterns | done |
| V5 | Correlations on the Overview: calories vs weight change, sleep vs training, any two measures | done |
| M5 | Hourly sync, nightly backup, Windows autostart (`hd start`, `hd stop`, `hd backup`, `hd autostart`) | done |
| Strength | Strength tab: main lifts vs the general population (Cooper norms) or powerlifting competitors, percentile over time, all exercises balance | done |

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

### Checking the dashboard on your data

```powershell
uv run hd check
```

Runs every calculation behind the page (each period, Recap, Compare, correlations, exercises)
on your database and prints pass/fail with timings, how many days have each measure, and
notes on anything that makes numbers wrong or empty (a main lift with no matching Hevy
exercise, exercises without a muscle group, missing calorie targets, few weigh-ins, stale
syncs). It prints counts only, no health values and no secrets, so the output is safe to
share when asking for help. Exit code 1 if any calculation fails.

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

## Dashboard

```powershell
uv run hd serve
```

Opens http://127.0.0.1:8765 in your browser. Stop it with Ctrl+C. Options: `--port 8766`,
`--no-browser`, `--no-schedule` (no automatic sync or backup). If the dashboard is already
running, `hd serve` just opens it.

* Listens on 127.0.0.1 only, so nothing outside your PC can reach it. Requests with any
  other Host header are refused (protects against DNS rebinding).
* **Sync now** runs every source that has a key in `.env`. Only one sync runs at a time.
* d3 is stored in the repo (`web/static/vendor`), so the page works offline.
* The page reads only from the local database; it never calls Hevy or MacrosFirst itself.
* The font (Hanken Grotesk, SIL Open Font License) is stored in the repo too.

### Running in the background (M5)

While the server runs, it syncs every source every 60 minutes and backs up the database once a
day. You don't need a terminal window open for this:

| Command | What it does |
|---|---|
| `uv run hd autostart install` | Starts the dashboard hidden every time you log in to Windows, and starts it now |
| `uv run hd autostart status` | Whether autostart is on, the server is running, next sync, last backup |
| `uv run hd autostart remove` | Turns autostart off (a running server keeps going until `hd stop`) |
| `uv run hd start` | Starts the dashboard hidden now, without autostart |
| `uv run hd stop` | Stops the running dashboard |
| `uv run hd backup` | Backs up now; `--list` shows the backups |

Run them in the health-dashboard folder. Then open http://127.0.0.1:8765 (bookmark it).

* **Autostart** is a shortcut named `healthdash` in your Startup folder (Win+R, `shell:startup`).
  It runs `.venv\Scripts\pythonw.exe -m healthdash serve --background` in the project folder.
  No admin rights and no Task Scheduler entry; deleting the shortcut undoes it. If you move the
  project folder or delete `.venv`, run `hd autostart install` again.
* **Hidden server log:** `data\healthdash.log` (rotated at 1 MB, 3 old files kept). Scheduled
  sync results and backups are logged there, never keys or tokens.
* **Sync:** the first scheduled sync runs a minute after start, then every
  `sync_every_minutes`. If the PC slept, one catch-up sync runs on wake-up. It skips a turn while
  you press **Sync now**. An open page reloads its data when a scheduled sync brings new data.
* **Backups:** one a day after `backup_hour` (03:00). If the PC was off then, the backup runs at
  the next start. Files are `healthdash-YYYY-MM-DD-HHMM.sqlite`, the newest `backup_keep` (30)
  are kept, each is checked with SQLite's integrity check before it replaces anything. Only the
  database is backed up: `.env` and the Google sign-in in `data/` stay out, so a backup folder
  in OneDrive holds no secrets. The Data tab shows the last backup and the next sync.
* **Restore a backup:** `uv run hd stop`, copy the backup over `data\healthdash.sqlite` (delete
  `healthdash.sqlite-wal` and `-shm` next to it if present), then `uv run hd start`.

Settings in `config.toml`:

```toml
[paths]
backup_dir = ""              # empty = data/backups; e.g. "C:/Users/you/OneDrive/healthdash-backups"

[schedule]
sync_every_minutes = 60      # 0 = off
backup_hour = 3
backup_keep = 30             # 0 = no automatic backups
```

Restart the server after changing them (`hd stop`, then `hd start`).

### Period, comparison and week strip

The top bar sets one period for the whole page:

| Choice | Covers |
|---|---|
| This week | Monday to today |
| Last 4 / 12 weeks, 6 / 12 months | The last 28 / 84 / 182 / 365 days up to today |
| 2026, 2025, ... | That calendar year (this year up to today) |
| All data | From the first data point |
| Custom dates | Any range; pick both dates |
| A week in the strip | Click a week under the top bar; click it again to go back |

**Compare to** sets what the changes on the Overview tiles are measured against: the previous
period of the same length, the same period 52 weeks earlier (so weekdays line up), or nothing.
Green and red follow whether more is better (protein, steps, sleep) or worse (resting heart
rate). Weight and calories are neutral and shown in grey.

For a past period, everything is computed as it stood at the end of that period: rule flags,
TDEE, PRs and charts leave out anything later. The week strip always runs to today (orange:
trained, blue: food logged).

Charts show at least 12 weeks so short periods still have context; the Overview tiles cover
exactly the period. The period and comparison are remembered in the browser; the tab is in the
address (`#nutrition`), so reload and the back button work.

**Zoom per chart.** Every time chart has a − / + bar above it and zooms like a map: a click
on − widens the span by one smooth step, holding − keeps widening it until you let go, and +
does the same the other way. Ctrl + scroll (or a trackpad pinch) over a chart zooms freely.
The span always ends where the period ends and runs from the period up to all data (from the
first data point); the label shows the span shown. Each chart remembers its own zoom in the
browser. All history is fetched once (`/api/dashboard?period=custom&start=<first date>`) and
cut to the span in the browser, so the animation draws real data every frame. Calories by
weekday and rep ranges are averages over the range, so they are refetched for the exact
range when the zoom comes to rest. Tiles, flags and tables keep following the period.
"Hard sets per muscle" (one week) has no zoom.

API: `GET /api/dashboard?period=12w&cmp=prev`. `period` is `week`, `4w`, `12w`, `6m`, `12m`,
`all`, `y2026`, `w2026-11-16` (the week holding that date) or `custom` with `start` and `end`
(YYYY-MM-DD). `cmp` is `prev`, `yoy` or `none`. Older `?week=YYYY-MM-DD` links still work.

### Tabs

| Tab | Shows |
|---|---|
| Overview | Headline, 16 tiles (value, change vs the comparison, weekly sparkline), rule flags, a timeline of calories, weight, training time, steps and sleep on shared dates (daily up to 120 days, weekly beyond), and goals |
| Nutrition | Calories vs TDEE, macros, protein per kg, calories by weekday, fiber and water, TDEE by method, logging consistency |
| Body | Bodyweight and trend, weekly weight change against the band, Hevy body measurements |
| Training | One exercise in detail (pick it, or click an exercise name anywhere): best and change in e1RM, progress chart with records and goal, sets per week, records, recent sessions. Then sessions, tonnage, e1RM of the main lifts, hard sets per muscle (last full week and by week), rep ranges, PRs in the period |
| Strength | Squat, bench press and deadlift against the general population of your sex and age (default) or raw powerlifting competitors of your sex, age group and bodyweight: percentile tiles, strength profile, where you sit in the spread, percentile month by month, and every other exercise as a share of your own main lift (see below) |
| Recovery | Steps, sleep, resting heart rate and HRV (Google Health) |
| Compare | Two weeks, months or 4-week blocks side by side (all 16 stats with change), A and B by day, metrics over time (pick up to 4), exercises side by side (pick up to 4) |
| Recap | A look back over the period (pick a year for a yearly recap): big numbers with change, a calendar of every day (training, steps, calories on target or sleep), month-by-month bars, most trained exercises, main-lift strength start to end, and patterns |
| Data | Last sync and error per stream, Google sign-in state, how the numbers are worked out |
| Settings | Goals, targets, profile, TDEE and training settings, edited in the app (see below) |

### Correlations (Overview)

| Chart | How it works |
|---|---|
| Calories and weight change | One dot per complete week with food logged on 5+ days: average calories against the week's trend-weight change. Where the fitted line crosses zero is the intake that held weight steady; it is shown only when the link is at least moderate (r 0.3 or more). |
| Sleep and training | One dot per training day: hours asleep logged for that date against the day's volume compared with your usual for that weekday (weekdays with 3+ workouts). |
| Any two measures | Pick X and Y from 15 measures; dots are complete weeks or days. Weight change and workouts are weekly only. Food averages need 4+ logged days in a week; steps and calories burned use days the watch was worn. |

Each chart shows a least-squares line and Pearson's r, described as no clear link (under 0.1),
weak (under 0.3), moderate (under 0.5) or strong. It needs at least 5 points. A period too
short for a fair picture is widened backwards from its end, to 52 weeks or 90 days, and the
chart says so. A link is not proof of cause.

API: `GET /api/correlations?period=12w&x=steps&y=burn&by=week` (period parameters as for
`/api/dashboard`).

### Compare

| Part | How it works |
|---|---|
| A and B | Pick weeks, months or 4-week blocks. "Latest" skips one that has barely started (under 3 days of a week, 7 of a month, 14 of a block). Totals such as workouts or volume are compared per day when A and B differ in length. This part ignores the period at the top. |
| A and B by day | Day 1 is the first day of each period. Training time, volume and sets are shown as running totals, so a slow start is easy to see. |
| Metrics over time | Follows the period at the top. Up to 120 days: each point is the 7 days up to that date. Longer: one point per week. "One chart" scales every line from its own low to its own high; "Own scales" gives each measure its own row. |
| Exercises side by side | Best e1RM, heaviest set, volume or working sets per week for up to 4 exercises, plus a table for the period. e1RM change compares the first and last 4 weeks of the period (periods over 40 days). |

API: `GET /api/compare?a_start=&a_end=&b_start=&b_end=` (dates; at most 400 days each),
`GET /api/exercises` (all exercises, most sets first) and
`GET /api/exercises/detail?title=...&title=...` (sessions, records and goal, up to 6).

### Recap

| Part | How it works |
|---|---|
| Big numbers | Totals for the period, with the change against the comparison chosen at the top. Steps are summed over all days; the distance uses 0.75 m a step. |
| Every day | One square per day. Training: minutes (any workout counts as at least light). Steps: days with the watch worn, 1,000 to 15,000+. Calories: dark within 10% of the day's target, light when logged but off target. Sleep: 5.5 to 9 h. |
| Month by month | Calendar months clipped to the period; pale bars are partial months. Orange marks the best full month (not for calories, which have no better direction). |
| Strength | Per main lift: best e1RM in the first and the last 4 weeks of the period, and records set. |
| Worth knowing | Favourite training day, usual start time (median, local time), longest run of weeks reaching your weekly workout target, longest workout, heaviest week, weekend vs weekday calories. |

API: `GET /api/recap` with the same `period`, `start`, `end` and `cmp` parameters as `/api/dashboard`.

### Strength

| Part | How it works |
|---|---|
| Your lift | Best e1RM (Epley, sets of 1 to `e1rm_max_reps` reps, warm-ups left out) in the last 12 months, from the Hevy titles in `[training] main_lifts`. A lift not done for 12 months uses its all-time best and says so. |
| Compare against | **General population** (default): bench press from the Cooper Institute norms (1RM / bodyweight at the 5th, 25th, 50th, 75th and 95th percentile by sex and 10-year age band, Cooper Clinic patients on a machine bench), interpolated on the normal z scale. Squat and deadlift have no general-population norms, so they are estimated as the bench norm x the median squat/bench (men 1.51, women 1.81) and deadlift/bench (1.77, 2.21) ratio of raw lifters in OpenPowerlifting, and marked as estimates. **Powerlifting competitors**: the OpenPowerlifting table below. Competitors are far stronger than the public. |
| Who you are compared with | Sex and birth date from `[profile]` (Settings tab), bodyweight from the weight trend (MacrosFirst). The tab can override all three for a what-if view; nothing is saved. |
| Competitors baseline | OpenPowerlifting, raw (unequipped) only, each lifter once per lift at their best meet result with the bodyweight and age from that meet. Table of sex x age group x 2.5 kg bodyweight bin with the lift at every 2.5th percentile (`metrics/opl_baseline.json`, 0.8 MB). |
| Group | Bins within +/-5% of your bodyweight, widened by 2.5% steps up to +/-20% until 300 lifters are in it; if your age group is still too small, all ages. Percentile = share of the group below your lift. |
| Over time | Best e1RM of each month, compared at your weight trend and age group in that month. |
| Balance | Every other exercise done in 2+ sessions in 12 months: best e1RM as % of your bench press (chest, shoulders, triceps), squat (quads, glutes, calves, adductors, abductors) or deadlift (hamstrings, back, lats, traps, biceps, forearms), and x bodyweight. |

Competitors are a strong, self-selected group, so a percentile against them is far lower than
against the general public. The Cooper norms are a better everyday reference, with limits: one
measured lift (machine bench), five published percentiles, and clinic patients who were fitter
than average. Source of the Cooper values: The Cooper Institute, Physical Fitness Assessments
and Norms for Adults and Law Enforcement (2013), as listed at
https://fitnessnorms.com/strength/cooper-bench-press/ (`metrics/general.py`). To refresh the baseline, download the bulk CSV from
https://openpowerlifting.gitlab.io/opl-csv/bulk-csv.html, unzip it and run
`uv run python scripts/build_baseline.py path/to/openpowerlifting-YYYY-MM-DD.csv`.

This page uses data from the OpenPowerlifting project, https://www.openpowerlifting.org.
You may download a copy of the data at https://gitlab.com/openpowerlifting/opl-data. The data
is in the public domain.

API: `GET /api/strength`, optional `ref` (`general` or `competitors`), `sex` (M/F), `age` (an age group of that reference) and `bw` (kg).

### Settings tab

Goals and most settings can be edited in the app under **Settings**, without opening
`config.toml`:

| Section | Settings |
|---|---|
| Weight goal | Goal weight; weekly change (use MacrosFirst plan, gain, lose or maintain, in % bodyweight per week); band width |
| Weekly targets | Workouts per week; hard sets per muscle band; which muscles the volume check covers |
| Main lifts and strength goals | Add, rename or remove lifts, pick the Hevy exercises each counts, set an e1RM goal |
| Nutrition fallbacks | Calories and protein for days MacrosFirst has no target |
| TDEE, Profile, Training details | Main TDEE method, kcal per kg, height, birth date, sex, activity factor, secondary muscle weight, e1RM rep limit |

How it is stored:

* `config.toml` stays the default. A value saved in the app goes into the `app_setting` table
  in the local database and wins over the file, one setting at a time. It is included in the
  database backups.
* A changed setting shows "config.toml has: ..." with a **Use file value** link, which deletes
  the saved value so the file applies again.
* Saving a value equal to the file value stores nothing.
* Secrets, paths and the time zone cannot be edited in the app. The server accepts only the
  listed settings, checks each value's range, and saves all changes in one transaction or none.
  Saving needs the same `X-Healthdash` header as Sync, so other websites cannot change them.
* API: `GET /api/settings`, `PUT /api/settings` with `{"set": {key: value}, "reset": [key]}`.

### Goals

Edit them under **Settings**, or in `config.toml` (copy the `[goals]` block from
`config.example.toml`):

```toml
[goals]
sessions_per_week = 4    # weekly workout target
weight_kg = 0            # goal weight; 0 = use the MacrosFirst plan's target weight
# weight_rate_pct = 0.25 # weekly change, % bodyweight (+ gain, - lose); unset = plan

[goals.strength_e1rm_kg] # e1RM goal per main lift; 0 = none
"Squat" = 200
"Bench press" = 150
"Deadlift" = 250
```

| Goal | How it is worked out |
|---|---|
| Weekly change | Sets the weight-change band (rate +/- band width) the weight flag and Body charts use. Unset follows the MacrosFirst plan. |
| Goal weight | Progress from the plan's start weight to the goal. The estimated date uses the trend change over the last 4 weeks; if that is under 20 g a week or moving away, no date is shown. |
| This week | Protein on target and calories within 10% (logged days), workouts against `sessions_per_week`, tracked muscles inside `volume_band`. Early in a week (under 3 days) the previous week is shown. |
| Strength | Current: best e1RM of the last 4 weeks. Weeks to go: a straight line through the last 12 weekly bests (needs 4 or more). |

Tile notes: averages use only days with data (an unlogged day is unknown, not zero). Steps
and calories burned use days the watch was worn (1,000+ steps). Rule flags always use the last
7 complete days before the period ends.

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
uv run hd google probe       # sleep, resting HR or HRV empty? shows granted access and what Google returns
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
  settings.py          settings edited in the app (stored in the DB, override config.toml)
  logging_setup.py     logging with secret redaction
  cli.py               `hd` command (`python -m healthdash` runs the same)
  scheduler.py         hourly sync and daily backup while the server runs
  backup.py            SQLite online backup, newest N kept
  autostart.py         Windows Startup shortcut, hidden background start
  db/                  connection, migrations (PRAGMA user_version), raw payload store
  adapters/            one package per source (base.py defines the contract)
  metrics/             pure calculations (calc.py), DB queries (load.py), page data (dashboard.py,
                       compare.py, exercises.py, recap.py, correlate.py, strength.py), periods (period.py), goals (goals.py),
                       OpenPowerlifting baseline (baseline.py, opl_baseline.json), Cooper norms (general.py)
  web/                 FastAPI app and the static page
scripts/build_baseline.py  rebuilds opl_baseline.json from the OpenPowerlifting CSV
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
