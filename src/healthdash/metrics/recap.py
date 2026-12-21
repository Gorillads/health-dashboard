"""The Recap tab: a look back over the chosen period, in the spirit of a yearly review.

Big totals, one row per day for the calendar, month-by-month figures, the most trained
exercises, main-lift strength at the start and end, and a few patterns ("worth knowing").
Everything stops at the period end, like the rest of the dashboard.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta
from statistics import mean, median
from zoneinfo import ZoneInfo

from healthdash.config import Config
from healthdash.metrics import calc, compare, load, period

TOP_EXERCISES = 8
STRENGTH_WEEKS = 4        # strength "at the start" / "at the end": best e1RM of 4 weeks
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def months(start: date, end: date) -> list[tuple[date, date, bool]]:
    """Calendar months touching [start, end], clipped to it. The flag marks a clipped
    (partial) month."""
    out = []
    m = start.replace(day=1)
    while m <= end:
        nxt = (m + timedelta(days=32)).replace(day=1)
        a, b = max(m, start), min(nxt - timedelta(days=1), end)
        out.append((a, b, a != m or b != nxt - timedelta(days=1)))
        m = nxt
    return out


def longest_run(weekly_counts: list[int], target: int) -> int:
    """Longest run of consecutive weeks with at least `target` workouts."""
    best = run = 0
    for n in weekly_counts:
        run = run + 1 if n >= target else 0
        best = max(best, run)
    return best


def _workouts(conn: sqlite3.Connection, start: date, end: date, tz: ZoneInfo) -> list[dict]:
    out = []
    for w in conn.execute("SELECT local_date, start_time, end_time FROM workout "
                          "WHERE local_date BETWEEN ? AND ? ORDER BY start_time",
                          (start.isoformat(), end.isoformat())):
        st = datetime.fromisoformat(w["start_time"]).astimezone(tz)
        out.append({"date": w["local_date"], "start_h": st.hour + st.minute / 60,
                    "minutes": load._minutes(w["start_time"], w["end_time"])})
    return out


def _sets(conn: sqlite3.Connection, start: date, end: date) -> list[dict]:
    """Working sets of strength exercises in the period."""
    return [dict(r) for r in conn.execute(load._WORKING_SETS,
                                          (start.isoformat(), (end + timedelta(days=1)).isoformat()))
            if r["primary_muscle"] not in calc.NOT_COUNTED]


def strength(sets: list[dict], lifts: dict[str, list[str]], start: date, end: date,
             prs: list[dict], max_reps: int) -> list[dict]:
    """Per main lift: best e1RM in the first and last 4 weeks of the period, and records."""
    span = timedelta(weeks=STRENGTH_WEEKS) - timedelta(days=1)
    first_end, last_start = (start + span).isoformat(), (end - span).isoformat()
    out = []
    for lift, titles in lifts.items():
        mine = [s for s in sets if s["title"] in titles]
        e = [(s["local_date"], calc.e1rm_epley(s["weight_kg"], s["reps"], max_reps)) for s in mine]
        e = [(d, v) for d, v in e if v is not None]
        a = max((v for d, v in e if d <= first_end), default=None)
        b = max((v for d, v in e if d >= last_start), default=None)
        out.append({"lift": lift, "title": titles[0] if titles else None,
                    "start_kg": round(a, 1) if a else None, "end_kg": round(b, 1) if b else None,
                    "records": sum(1 for p in prs if p["exercise"] in titles
                                   and start.isoformat() <= p["date"] <= end.isoformat())})
    return out


def facts(day_rows: list[dict], workouts: list[dict], sessions_target: int) -> dict:
    """Patterns in the period. Any fact without enough data is None."""
    out: dict = {"favourite_day": None, "favourite_day_workouts": None, "usual_start": None,
                 "longest_run_weeks": None, "run_target": sessions_target,
                 "longest_workout_min": None, "longest_workout_date": None,
                 "heaviest_week": None, "heaviest_week_kg": None,
                 "weekend_kcal_diff": None}
    if workouts:
        days = Counter(date.fromisoformat(w["date"]).weekday() for w in workouts)
        fav, n = days.most_common(1)[0]
        out.update(favourite_day=WEEKDAYS[fav], favourite_day_workouts=n,
                   usual_start=round(median(w["start_h"] for w in workouts), 2))
        timed = [w for w in workouts if w["minutes"]]
        if timed:
            lw = max(timed, key=lambda w: w["minutes"])
            out.update(longest_workout_min=round(lw["minutes"]), longest_workout_date=lw["date"])
    weeks: dict[str, dict] = {}
    for r in day_rows:
        wk = calc.monday(date.fromisoformat(r["date"])).isoformat()
        w = weeks.setdefault(wk, {"n": 0, "kg": 0})
        w["n"] += r["workouts"] or 0
        w["kg"] += r["tonnage_kg"] or 0
    if workouts and weeks:
        out["longest_run_weeks"] = longest_run([w["n"] for w in weeks.values()], sessions_target)
        hw = max(weeks, key=lambda k: weeks[k]["kg"])
        if weeks[hw]["kg"]:
            out.update(heaviest_week=hw, heaviest_week_kg=weeks[hw]["kg"])
    logged = [r for r in day_rows if r["kcal_in"] is not None]
    wkd = [r["kcal_in"] for r in logged if date.fromisoformat(r["date"]).weekday() < 5]
    wnd = [r["kcal_in"] for r in logged if date.fromisoformat(r["date"]).weekday() >= 5]
    if len(wkd) >= 4 and len(wnd) >= 2:
        out["weekend_kcal_diff"] = round(mean(wnd) - mean(wkd))
    return out


def build(conn: sqlite3.Connection, cfg: Config, today: date, period_name: str | None = None,
          start: date | None = None, end: date | None = None, cmp: str = "prev") -> dict:
    first = load.first_date(conn)
    name, p_start, p_end = period.resolve(period_name, today, first, start, end)
    tz = ZoneInfo(cfg.timezone)
    days = load.daily(conn, today)
    sessions = load.sessions(conn, date(1900, 1, 1))
    max_reps = cfg.training.e1rm_max_reps
    prs = calc.pr_events(load.lift_sets(conn), max_reps)
    primary = 28 if 28 in cfg.tdee.windows_days else cfg.tdee.windows_days[0]
    kw = {"kcal_per_kg": cfg.tdee.kcal_per_kg, "tdee_days": primary,
          "tdee_method": cfg.tdee.primary_method}

    def st(a: date, b: date) -> dict:
        return period.stats(days, sessions, prs, a, b, **kw)

    rows = compare.day_rows(days, sessions, p_start, p_end, today)
    sets = _sets(conn, p_start, p_end)
    workouts = _workouts(conn, p_start, p_end, tz)
    cr = period.compare_range(p_start, p_end, cmp)
    cmp_ok = cr is not None and first is not None and cr[1] >= first
    by_title = Counter(s["title"] for s in sets)
    trend_before = next((d["trend_kg"] for d in reversed(days)
                         if d["date"] < p_start and d.get("trend_kg")), None)
    worn_steps = [r["steps"] for r in rows if r["steps"] is not None and r["steps"] >= calc.WORN_MIN_STEPS]
    return {
        "period": {"name": name, "start": p_start.isoformat(), "end": p_end.isoformat(),
                   "compare_mode": cmp,
                   "compare": {"start": cr[0].isoformat(), "end": cr[1].isoformat()}
                   if cmp_ok else None,
                   "years": list(range(first.year, today.year + 1)) if first else []},
        "stats": st(p_start, p_end),
        "compare_stats": st(*cr) if cmp_ok else None,
        "totals": {
            "reps": round(sum(s["reps"] or 0 for s in sets)),
            "steps": round(sum(r["steps"] or 0 for r in rows)),
            "steps_days": len(worn_steps),
            "kcal_target_days": sum(1 for r in rows if r["kcal_in"] is not None
                                    and r["kcal_target"]),
            "kcal_band_days": sum(1 for r in rows if r["kcal_in"] is not None and r["kcal_target"]
                                  and abs(r["kcal_in"] - r["kcal_target"]) <= 0.1 * r["kcal_target"]),
            "trend_start_kg": round(trend_before, 2) if trend_before else None,
        },
        "days": rows,
        "months": [{"month": a.strftime("%Y-%m"), "start": a.isoformat(), "end": b.isoformat(),
                    "partial": part, **{k: v for k, v in st(a, b).items()
                                        if k in ("sessions", "training_min", "tonnage_kg", "kcal",
                                                 "steps", "sleep_h", "prs", "logged_days",
                                                 "days")}}
                   for a, b, part in months(p_start, p_end)],
        "top_exercises": [{"title": t, "sets": n} for t, n in by_title.most_common(TOP_EXERCISES)],
        "strength": strength(sets, cfg.training.main_lifts, p_start, p_end, prs, max_reps),
        "facts": facts(rows, workouts, max(1, cfg.goals.sessions_per_week)),
        "today": today.isoformat(),
    }
