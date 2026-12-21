"""`hd check`: run every page calculation on the real database and report what works.

Prints pass/fail, timings, data coverage counts and data-quality notes. It never prints
health values, names of foods, or secrets, so the output is safe to share for support.
Exercise and lift names are printed only where a setting refers to them.
"""

from __future__ import annotations

import sqlite3
import time
import traceback
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

from healthdash import settings
from healthdash.config import Config
from healthdash.metrics import compare, correlate, dashboard, exercises, load, recap

PERIODS = ("week", "4w", "12w", "6m", "12m", "all")


def _run(name: str, fn: Callable[[], object]) -> dict:
    t = time.perf_counter()
    try:
        fn()
        return {"check": name, "ok": True, "ms": round((time.perf_counter() - t) * 1000),
                "error": None}
    except Exception as e:  # noqa: BLE001 - reported, never raised
        tb = traceback.extract_tb(e.__traceback__)[-1]
        where = f"{Path(tb.filename).name}:{tb.lineno}"
        return {"check": name, "ok": False, "ms": round((time.perf_counter() - t) * 1000),
                "error": f"{type(e).__name__} at {where}: {e}"[:300]}


def checks(conn: sqlite3.Connection, file_cfg: Config, today: date) -> list[dict]:
    cfg = settings.effective(conn, file_cfg)
    out = [_run("settings: load and validate", lambda: settings.payload(conn, file_cfg))]
    names = list(PERIODS) + [f"y{today.year}"]
    first = load.first_date(conn)
    if first and first.year < today.year:
        names.append(f"y{today.year - 1}")
    for p in names:
        out.append(_run(f"dashboard {p}", lambda p=p: dashboard.build(conn, cfg, today, p)))
        out.append(_run(f"dashboard {p}, vs last year",
                        lambda p=p: dashboard.build(conn, cfg, today, p, compare="yoy")))
        out.append(_run(f"recap {p}", lambda p=p: recap.build(conn, cfg, today, p)))
        out.append(_run(f"correlations {p}", lambda p=p: correlate.build(conn, cfg, today, p)))
        out.append(_run(f"correlations {p}, by day", lambda p=p: correlate.build(
            conn, cfg, today, p, x="kcal", y="sleep", by="day")))
    mon = today - timedelta(days=today.weekday())
    m1 = today.replace(day=1)
    m0 = (m1 - timedelta(days=1)).replace(day=1)
    out.append(_run("compare: this week vs last", lambda: compare.build(
        conn, cfg, today, (mon, mon + timedelta(days=6)),
        (mon - timedelta(weeks=1), mon - timedelta(days=1)))))
    out.append(_run("compare: this month vs last", lambda: compare.build(
        conn, cfg, today, (m1, today), (m0, m1 - timedelta(days=1)))))
    out.append(_run("compare: last week vs a year earlier", lambda: compare.build(
        conn, cfg, today, (mon - timedelta(weeks=1), mon - timedelta(days=1)),
        (mon - timedelta(weeks=53), mon - timedelta(weeks=52, days=1)))))
    out.append(_run("exercises: list", lambda: exercises.catalog(conn)))
    top = [e["title"] for e in exercises.catalog(conn)[:6]] if out[-1]["ok"] else []
    out.append(_run("exercises: top 6 in detail", lambda: exercises.detail(conn, cfg, top)))
    return out


def coverage(conn: sqlite3.Connection, today: date) -> dict:
    """Counts only: how many days have each measure, in total and in the last 28 days."""
    first = load.first_date(conn)
    since = (today - timedelta(days=28)).isoformat()
    metrics = {}
    for m in ("weight_kg", "kcal_in", "kcal_target", "protein_g", "steps", "kcal_out",
              "sleep_min", "resting_hr", "hrv_ms"):
        n, recent, src = conn.execute(
            "SELECT COUNT(*), SUM(date >= ?), GROUP_CONCAT(DISTINCT source) "
            "FROM daily_metric_resolved WHERE metric = ?", (since, m)).fetchone()
        metrics[m] = {"days": n, "last_28": recent or 0, "source": src or "-"}
    w = conn.execute("SELECT COUNT(*), SUM(local_date >= ?), SUM(end_time IS NULL) "
                     "FROM workout", (since,)).fetchone()
    return {"first_date": first.isoformat() if first else None, "metrics": metrics,
            "workouts": {"total": w[0], "last_28": w[1] or 0, "no_end_time": w[2] or 0}}


GOOGLE_METRICS = ("steps", "kcal_out", "sleep_min", "resting_hr", "hrv_ms")


def google_notes(conn: sqlite3.Connection, cfg: Config) -> list[str]:
    """Why steps, calories burned, sleep and heart data are empty, if they are."""
    n = conn.execute(
        f"SELECT COUNT(*) FROM daily_metric_resolved WHERE metric IN "
        f"({','.join('?' * len(GOOGLE_METRICS))})", GOOGLE_METRICS).fetchone()[0]
    if n:
        return []
    from healthdash.adapters.google_health import setup as gsetup
    head = "No steps, calories burned, sleep or heart data: "
    if not gsetup.configured():
        return [head + "Google Health is not set up (GOOGLE_OAUTH_CLIENT_FILE is empty in "
                ".env). See 'Google Health' in the README."]
    if not gsetup.token_store(cfg).path.exists():
        return [head + "Google is set up but not signed in. Run: uv run hd google auth, "
                "then: uv run hd sync google"]
    rows = conn.execute("SELECT source, last_success_at, last_error FROM sync_state "
                        "WHERE source LIKE 'google%'").fetchall()
    if not rows:
        return [head + "signed in, but never synced. Run: uv run hd sync google"]
    errs = [r["source"] for r in rows if r["last_error"]]
    if errs:
        return [head + f"the last Google sync failed ({', '.join(errs)}). Run: uv run hd "
                "google status, then: uv run hd sync google, and share the output."]
    return [head + "Google syncs run without errors but return no days. The watch data may "
            "not reach Google Health: check that the Fitbit app syncs, then run: "
            "uv run hd sync google --full"]


def notes(conn: sqlite3.Connection, file_cfg: Config, today: date) -> list[str]:
    """Things that make numbers wrong or empty, and how to fix them."""
    cfg = settings.effective(conn, file_cfg)
    out = []
    known = load.exercise_titles(conn)
    for lift, titles in cfg.training.main_lifts.items():
        if not set(titles) & known:
            out.append(f"Main lift '{lift}' matches no Hevy exercise. Fix it in Settings, "
                       "Main lifts.")
    for lift, goal in cfg.goals.strength_e1rm_kg.items():
        if goal and lift not in cfg.training.main_lifts:
            out.append(f"Strength goal for '{lift}', which is not a main lift.")
    unmapped = conn.execute(
        "SELECT COUNT(DISTINCT e.title) FROM workout_exercise e LEFT JOIN exercise_muscles m "
        "ON m.exercise_template_id = e.exercise_template_id "
        "WHERE m.primary_muscle IS NULL OR m.primary_muscle = ''").fetchone()[0]
    if unmapped:
        out.append(f"{unmapped} exercise(s) have no muscle group, so they are left out of "
                   "volume per muscle and records. Run: uv run hd hevy muscles-export")
    out += google_notes(conn, file_cfg)
    first_t, before = conn.execute(
        "SELECT MIN(date), (SELECT COUNT(*) FROM daily_metric_resolved a WHERE a.metric = 'kcal_in' "
        "AND a.date < (SELECT MIN(date) FROM daily_metric_resolved WHERE metric = 'kcal_target')) "
        "FROM daily_metric_resolved WHERE metric = 'kcal_target'").fetchone()
    if first_t and before:
        out.append(f"{before} logged days before {first_t} have no MacrosFirst calorie target. "
                   "They count as logged, but not as on or off target.")
    since = (today - timedelta(days=28)).isoformat()
    no_target = conn.execute(
        "SELECT COUNT(*) FROM daily_metric_resolved a WHERE a.metric = 'kcal_in' AND a.date >= ? "
        "AND NOT EXISTS (SELECT 1 FROM daily_metric_resolved b WHERE b.date = a.date "
        "AND b.metric = 'kcal_target')", (since,)).fetchone()[0]
    if no_target:
        out.append(f"{no_target} of the last 28 logged days have no calorie target from "
                   "MacrosFirst; the calorie flag uses the fallback in Settings for them.")
    weighed = conn.execute("SELECT COUNT(*) FROM daily_metric_resolved WHERE metric = 'weight_kg' "
                           "AND date >= ?", (since,)).fetchone()[0]
    if weighed < 8:
        out.append(f"Only {weighed} weigh-ins in the last 28 days; TDEE and weight trend "
                   "need at least 2 a week to be reliable.")
    for r in conn.execute("SELECT source, last_success_at, last_error FROM sync_state"):
        if r["last_error"]:
            out.append(f"Last {r['source']} sync had an error (see the Data tab).")
        elif not r["last_success_at"] or r["last_success_at"][:10] < (
                today - timedelta(days=2)).isoformat():
            out.append(f"{r['source']} has not synced in over 2 days.")
    n_over = len(settings.stored(conn))
    if n_over:
        out.append(f"{n_over} setting(s) are saved in the app and override config.toml.")
    return out
