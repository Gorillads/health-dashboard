"""Assemble everything the dashboard page shows into one JSON-ready dict."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from statistics import mean

from healthdash.config import Config
from healthdash.metrics import calc, load

DAILY_DAYS = 120
WEEKS = 16
E1RM_WEEKS = 26
VOLUME_WEEKS = 12
TRAINING_WEEKS = 26
REP_RANGE_WEEKS = 12
PR_WEEKS = 8
PR_MAX = 12


def weight_band(plan: dict | None, cfg: Config) -> tuple[tuple[float, float], str]:
    """Target band for weekly weight change, % bodyweight/week, and where it came from."""
    tol = cfg.targets.weight_rate_tolerance_pct
    if plan and plan.get("weekly_rate_pct") is not None and plan.get("weight_goal"):
        sign = {"gain": 1, "lose": -1, "maintain": 0}.get(plan["weight_goal"], 1)
        r = sign * plan["weekly_rate_pct"]
        return (round(r - tol, 3), round(r + tol, 3)), "MacrosFirst plan"
    lo, hi = cfg.targets.weekly_weight_rate_pct
    return (lo, hi), "config.toml"


def wearable_note(windows: list[dict]) -> str:
    if not any(w["wearable_days"] for w in windows):
        return "no Google Health data yet (run: uv run hd google auth, then sync)"
    return (f"average calories burned on days the watch was worn "
            f"({calc.WORN_MIN_STEPS:,}+ steps), shown when worn at least half the days")


def view_week(requested: date | None, today: date) -> date | None:
    """Monday of a past week to view, or None for the live view (this week)."""
    if requested is None:
        return None
    wk = calc.monday(requested)
    return wk if wk < calc.monday(today) else None


def build(conn: sqlite3.Connection, cfg: Config, today: date,
          week: date | None = None) -> dict:
    """The dashboard as of `today` (live), or as of the end of a past `week` (its Monday):
    then everything is computed as if today were the Monday after, and nothing later is read.
    """
    real_today = today
    week = view_week(week, today)
    if week is not None:
        today = week + timedelta(days=7)
        until = today
        days = load.daily(conn, today - timedelta(days=1), partial_today=False)
    else:
        until = today + timedelta(days=1)
        days = load.daily(conn, today)
    complete = [d for d in days if d["date"] < today]
    last7 = complete[-7:]
    weeks = calc.weekly(days, today)
    plan = load.plan(conn)
    band, band_source = weight_band(plan, cfg)

    # ---- TDEE --------------------------------------------------------------------------
    windows = [calc.tdee_window(complete, w, cfg.tdee.kcal_per_kg)
               for w in cfg.tdee.windows_days]
    trend_now = next((d["trend_kg"] for d in reversed(days) if d["trend_kg"]), None)
    formula, formula_note = calc.tdee_formula(trend_now, cfg.profile, today)
    primary_window = 28 if 28 in cfg.tdee.windows_days else cfg.tdee.windows_days[0]
    method = cfg.tdee.primary_method
    pw = next(w for w in windows if w["window_days"] == primary_window)
    primary = {"trend_slope": pw["trend_slope"], "endpoints": pw["endpoints"],
               "formula": formula, "wearable": pw["wearable"]}.get(method)
    history = []
    for wk in weeks[-WEEKS:]:
        end = date.fromisoformat(wk["week"]) + timedelta(days=6)
        upto = [d for d in complete if d["date"] <= end]
        if len(upto) >= primary_window:
            t = calc.tdee_window(upto, primary_window, cfg.tdee.kcal_per_kg)
            history.append({"week": wk["week"], "tdee": t.get(method, t["trend_slope"]),
                            "intake_avg": t["intake_avg"], "quality": t["quality"]})

    # ---- training ----------------------------------------------------------------------
    vol_since = calc.monday(today) - timedelta(weeks=VOLUME_WEEKS)
    vol = load.volume_by_week(conn, vol_since, cfg.training.secondary_muscle_weight, until)
    last_complete_week = (calc.monday(today) - timedelta(weeks=1)).isoformat()
    e1rm = load.e1rm_by_week(conn, cfg.training.main_lifts,
                             calc.monday(today) - timedelta(weeks=E1RM_WEEKS),
                             cfg.training.e1rm_max_reps, until)
    sess = load.sessions(conn, calc.monday(today) - timedelta(weeks=TRAINING_WEEKS), until)
    last_train_week = week if week is not None else calc.monday(today)
    reps_since = calc.monday(today) - timedelta(weeks=REP_RANGE_WEEKS)
    pr_since = (today - timedelta(weeks=PR_WEEKS)).isoformat()
    prs = [p for p in calc.pr_events(load.lift_sets(conn, until), cfg.training.e1rm_max_reps)
           if p["date"] >= pr_since][::-1][:PR_MAX]
    known = load.exercise_titles(conn)
    first = load.first_date(conn)
    unmatched = [lift for lift, titles in cfg.training.main_lifts.items()
                 if not set(titles) & known]

    # ---- headline figures --------------------------------------------------------------
    def avg(key, rows):
        vals = [r[key] for r in rows if r.get(key) is not None]
        return round(mean(vals)) if vals else None
    done_weeks = [w for w in weeks if w["complete"] and w["rate_pct"] is not None]
    kpi = {
        "as_of": next((d["date"].isoformat() for d in reversed(days) if d["trend_kg"]), None),
        "trend_kg": round(trend_now, 2) if trend_now else None,
        "rate_pct": done_weeks[-1]["rate_pct"] if done_weeks else None,
        "kcal_7d": avg("kcal_in", last7), "kcal_target_7d": avg("kcal_target", last7),
        "protein_7d": avg("protein_g", last7),
        "protein_target_7d": avg("protein_target_g", last7),
        "logged_days_7d": sum(1 for d in last7 if d["kcal_in"] is not None),
        "tdee": primary, "tdee_method": method, "tdee_window": primary_window,
    }

    flags = [
        calc.flag_calories(last7, cfg.targets.calories_kcal),
        calc.flag_protein(last7, cfg.targets.protein_g),
        calc.flag_weight_rate(weeks, band),
        calc.flag_strength(e1rm),
        calc.flag_volume(vol.get(last_complete_week, {}), cfg.training.tracked_muscles,
                         cfg.training.volume_band),
    ]

    def iso(d):
        return {**d, "date": d["date"].isoformat()}
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "today": real_today.isoformat(),
        "kpi": kpi,
        "flags": flags,
        "daily": [iso(d) for d in days],
        "daily_default_days": DAILY_DAYS,
        "weekday": calc.weekday_intake(complete),
        "weekly": weeks[-WEEKS:],
        "tdee": {"windows": windows, "formula": formula, "formula_note": formula_note,
                 "wearable_note": wearable_note(windows),
                 "primary_method": method, "primary_window": primary_window,
                 "history": history, "kcal_per_kg": cfg.tdee.kcal_per_kg},
        "volume": {"weeks": sorted(vol), "by_week": vol, "last_complete_week":
                   last_complete_week, "band": list(cfg.training.volume_band),
                   "tracked": cfg.training.tracked_muscles},
        "e1rm": {lift: [{"week": w, "e1rm_kg": v} for w, v in rows]
                 for lift, rows in e1rm.items()},
        "e1rm_unmatched": unmatched,
        "training": {"weeks": calc.training_weeks(sess, today, TRAINING_WEEKS,
                                                  last_train_week),
                     "rep_ranges": load.rep_ranges(conn, reps_since, until),
                     "rep_range_weeks": REP_RANGE_WEEKS,
                     "prs": prs, "pr_weeks": PR_WEEKS},
        "measurements": load.measurements(conn, until),
        "view": {"week": week.isoformat() if week else None,
                 "this_week": calc.monday(real_today).isoformat(),
                 "first_week": calc.monday(first).isoformat() if first else None},
        "plan": plan,
        "weight_band": {"pct": list(band), "source": band_source},
        "sync": load.sync_state(conn),
    }
