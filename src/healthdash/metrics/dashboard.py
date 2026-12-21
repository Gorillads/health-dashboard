"""Assemble everything the dashboard page shows into one JSON-ready dict."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from statistics import mean

from healthdash.config import Config
from healthdash.metrics import calc, goals, load, period

E1RM_WEEKS = 26      # the e1RM chart shows at least this many weeks
PR_MAX = 25          # newest PRs listed for the period
WEEKDAY_MIN_DAYS = 56


def weight_band(plan: dict | None, cfg: Config) -> tuple[tuple[float, float], str]:
    """Target band for weekly weight change, % bodyweight/week, and where it came from."""
    tol = cfg.targets.weight_rate_tolerance_pct
    if cfg.goals.weight_rate_pct is not None:
        r = cfg.goals.weight_rate_pct
        return (round(r - tol, 3), round(r + tol, 3)), "your settings"
    if plan and plan.get("weekly_rate_pct") is not None and plan.get("weight_goal"):
        sign = {"gain": 1, "lose": -1, "maintain": 0}.get(plan["weight_goal"], 1)
        r = sign * plan["weekly_rate_pct"]
        return (round(r - tol, 3), round(r + tol, 3)), "MacrosFirst plan"
    lo, hi = cfg.targets.weekly_weight_rate_pct
    return (lo, hi), "config.toml [targets]"


def wearable_note(windows: list[dict]) -> str:
    if not any(w["wearable_days"] for w in windows):
        return "no Google Health data yet (run: uv run hd google auth, then sync)"
    return (f"average calories burned on days the watch was worn "
            f"({calc.WORN_MIN_STEPS:,}+ steps), shown when worn at least half the days")


def build(conn: sqlite3.Connection, cfg: Config, today: date,
          period_name: str | None = None, start: date | None = None,
          end: date | None = None, compare: str = "prev") -> dict:
    """The dashboard for a period (see period.resolve). Everything is computed as it stood
    at the end of the period: nothing dated later is read, except the week strip, which
    always runs to today. Charts show at least period.MIN_CHART_WEEKS weeks for context.
    """
    real_today = today
    first = load.first_date(conn)
    name, p_start, p_end = period.resolve(period_name, today, first, start, end)
    cmp_range = period.compare_range(p_start, p_end, compare)
    all_days = load.daily(conn, today)
    days = [d for d in all_days if d["date"] <= p_end]
    live = p_end >= today
    today = today if live else p_end + timedelta(days=1)   # the "as of" day
    until = p_end + timedelta(days=1)
    cs = period.chart_start(p_start, p_end)
    complete = [d for d in days if d["date"] < today]
    last7 = complete[-7:]
    weeks = [w for w in calc.weekly(days, today) if w["week"] >= cs.isoformat()]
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
    for wk in weeks:
        wk_end = date.fromisoformat(wk["week"]) + timedelta(days=6)
        upto = [d for d in complete if d["date"] <= wk_end]
        if len(upto) >= primary_window:
            t = calc.tdee_window(upto, primary_window, cfg.tdee.kcal_per_kg)
            history.append({"week": wk["week"], "tdee": t.get(method, t["trend_slope"]),
                            "intake_avg": t["intake_avg"], "quality": t["quality"]})

    # ---- training ----------------------------------------------------------------------
    vol = load.volume_by_week(conn, cs, cfg.training.secondary_muscle_weight, until)
    last_complete_week = (calc.monday(today) - timedelta(weeks=1)).isoformat()
    e1rm = load.e1rm_by_week(conn, cfg.training.main_lifts,
                             min(cs, calc.monday(today) - timedelta(weeks=E1RM_WEEKS)),
                             cfg.training.e1rm_max_reps, until)
    all_sess = load.sessions(conn, date(1900, 1, 1))
    sess = [s for s in all_sess if s["date"] < until]
    last_train_week = calc.monday(p_end)
    n_train_weeks = (last_train_week - cs).days // 7 + 1
    all_prs = calc.pr_events(load.lift_sets(conn, until), cfg.training.e1rm_max_reps)
    in_period = [p for p in all_prs if p_start.isoformat() <= p["date"] <= p_end.isoformat()]
    prs = in_period[::-1][:PR_MAX]
    known = load.exercise_titles(conn)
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

    kw = {"kcal_per_kg": cfg.tdee.kcal_per_kg, "tdee_days": primary_window,
          "tdee_method": method}
    cmp_ok = cmp_range is not None and first is not None and cmp_range[1] >= first
    period_block = {
        "name": name, "start": p_start.isoformat(), "end": p_end.isoformat(),
        "live": live, "compare_mode": compare,
        "compare": {"start": cmp_range[0].isoformat(), "end": cmp_range[1].isoformat()}
        if cmp_ok else None,
        "stats": period.stats(days, all_sess, all_prs, p_start, p_end, **kw),
        "compare_stats": period.stats(days, all_sess, all_prs, *cmp_range, **kw)
        if cmp_ok else None,
        "sparks": period.sparks(days, all_sess, all_prs, p_start, p_end, **kw),
        "chart_start": cs.isoformat(),
        "first_date": first.isoformat() if first else None,
        "years": list(range(first.year, real_today.year + 1)) if first else [],
        "strip": period.strip(all_days, all_sess, real_today),
    }

    def iso(d):
        return {**d, "date": d["date"].isoformat()}
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "today": real_today.isoformat(),
        "kpi": kpi,
        "flags": flags,
        "daily": [iso(d) for d in days if d["date"] >= cs],
        "weekday": calc.weekday_intake(
            [d for d in complete if d["date"] >= min(p_start, today - timedelta(days=WEEKDAY_MIN_DAYS))],
            n_weeks=10_000),
        "weekly": weeks,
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
        "training": {"weeks": calc.training_weeks(sess, today, n_train_weeks,
                                                  last_train_week),
                     "rep_ranges": load.rep_ranges(conn, p_start, until),
                     "prs": prs, "prs_in_period": len(in_period)},
        "measurements": load.measurements(conn, until),
        "period": period_block,
        "sessions": [{**x, "date": x["date"].isoformat()} for x in sess if x["date"] >= cs],
        "goals": {
            "weight": goals.weight_goal(days, plan, cfg.goals.weight_kg, p_end),
            "week": goals.week_targets(
                days, sess, vol, p_end, sessions_target=cfg.goals.sessions_per_week,
                tracked=cfg.training.tracked_muscles, band=cfg.training.volume_band),
            "strength": goals.strength_goals(e1rm, cfg.goals.strength_e1rm_kg, p_end),
        },
        "plan": plan,
        "main_lifts": cfg.training.main_lifts,
        "weight_band": {"pct": list(band), "source": band_source},
        "sync": load.sync_state(conn),
    }
