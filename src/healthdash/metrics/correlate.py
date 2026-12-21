"""Correlations for the Overview tab: two fixed questions and "any two metrics".

Points are weeks (Monday to Sunday, complete weeks only) or days, inside the period. A
period too short for a fair picture is widened backwards from its end: weeks to the last
52, days to the last 90. A straight-line fit gives the slope and Pearson's r. A link is not
proof of cause, and the page says so.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from math import sqrt
from statistics import mean

from healthdash.config import Config
from healthdash.metrics import calc, compare, load, period

MIN_POINTS = 5
MIN_WEEKS, WIDE_WEEKS = 8, 52
MIN_DAYS, WIDE_DAYS = 30, 90
MIN_LOGGED = 4          # a week's food averages need at least this many logged days
ENERGY_MIN_LOGGED = 5   # and the calories/weight question a little more
BREAK_EVEN_MIN_R = 0.3  # a "steady weight" intake is only shown from a moderate link up
WEEKDAY_MIN = 3         # workouts on a weekday before "your usual" for it is trusted


def fit(points: Sequence[tuple[float, float]]) -> dict | None:
    """Least-squares line y = a + b x and Pearson's r. None below MIN_POINTS or when x
    or y does not vary."""
    if len(points) < MIN_POINTS:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    mx, my = mean(xs), mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in points)
    b = sxy / sxx
    return {"a": my - b * mx, "b": b, "r": round(sxy / sqrt(sxx * syy), 3), "n": len(points)}


def strength(r: float) -> str:
    a = abs(r)
    return "none" if a < 0.1 else "weak" if a < 0.3 else "moderate" if a < 0.5 else "strong"


# key: (label, unit, weekly value from period.stats, daily value from compare.day_rows)
def _food(k: str) -> Callable[[dict], float | None]:
    return lambda s: s[k] if s["logged_days"] >= MIN_LOGGED else None


def _worn(k: str) -> Callable[[dict], float | None]:
    return lambda r: r[k] if (r["steps"] or 0) >= calc.WORN_MIN_STEPS else None


METRICS: dict[str, tuple[str, str, Callable[[dict], float | None], Callable | None]] = {
    "kcal": ("Calories in", "kcal/day", _food("kcal"), lambda r: r["kcal_in"]),
    "protein": ("Protein", "g/day", _food("protein_g"), lambda r: r["protein_g"]),
    "carbs": ("Carbs", "g/day", _food("carbs_g"), lambda r: r["carbs_g"]),
    "fat": ("Fat", "g/day", _food("fat_g"), lambda r: r["fat_g"]),
    "weight_change": ("Weight change", "g/week",
                      lambda s: s["weight_change_kg"] * 1000
                      if s["weight_change_kg"] is not None else None, None),
    "weight": ("Trend weight", "kg", lambda s: s["weight_kg"], lambda r: r["trend_kg"]),
    "steps": ("Steps", "per day", lambda s: s["steps"], _worn("steps")),
    "burn": ("Burned (watch)", "kcal/day", lambda s: s["kcal_out"], _worn("kcal_out")),
    "sleep": ("Sleep", "h/night", lambda s: s["sleep_h"],
              lambda r: r["sleep_min"] / 60 if r["sleep_min"] is not None else None),
    "rhr": ("Resting heart rate", "bpm", lambda s: s["resting_hr"], lambda r: r["resting_hr"]),
    "hrv": ("HRV", "ms", lambda s: s["hrv_ms"], lambda r: r["hrv_ms"]),
    "sessions": ("Workouts", "per week", lambda s: s["sessions"], None),
    "train_min": ("Training time", "min", lambda s: s["training_min"], lambda r: r["train_min"]),
    "tonnage": ("Volume lifted", "t", lambda s: s["tonnage_kg"] / 1000,
                lambda r: r["tonnage_kg"] / 1000 if r["tonnage_kg"] is not None else None),
    "sets": ("Working sets", "", lambda s: s["working_sets"], lambda r: r["sets"]),
}


def window(start: date, end: date, by: str) -> tuple[date, bool]:
    """Start of the analysis window and whether it was widened beyond the period."""
    days = (end - start).days + 1
    if by == "week" and days < MIN_WEEKS * 7:
        return end - timedelta(weeks=WIDE_WEEKS) + timedelta(days=1), True
    if by == "day" and days < MIN_DAYS:
        return end - timedelta(days=WIDE_DAYS - 1), True
    return start, False


def complete_weeks(start: date, end: date) -> list[tuple[date, date]]:
    wk = calc.monday(start)
    if wk < start:
        wk += timedelta(weeks=1)
    out = []
    while wk + timedelta(days=6) <= end:
        out.append((wk, wk + timedelta(days=6)))
        wk += timedelta(weeks=1)
    return out


def _result(pts: list[dict]) -> dict:
    f = fit([(p["x"], p["y"]) for p in pts])
    if f:
        f["strength"] = strength(f["r"])
    return {"points": pts, "fit": f}


def energy_balance(week_stats: list[tuple[date, dict]]) -> dict:
    """Weekly average calories against the week's trend-weight change. Where the line
    crosses zero change is the intake that held weight steady."""
    pts = [{"x": s["kcal"], "y": s["weight_change_kg"] * 1000, "date": wk.isoformat()}
           for wk, s in week_stats
           if s["logged_days"] >= ENERGY_MIN_LOGGED and s["kcal"] is not None
           and s["weight_change_kg"] is not None]
    out = _result(pts)
    f = out["fit"]
    ok = f is not None and f["b"] > 0 and f["r"] >= BREAK_EVEN_MIN_R
    out["break_even_kcal"] = round(-f["a"] / f["b"]) if ok else None
    return out


def sleep_training(rows: list[dict]) -> dict:
    """Per training day: hours asleep that night (the sleep logged on that date) against
    the day's volume compared with your usual for that weekday."""
    days = [r for r in rows if r["workouts"] and r["tonnage_kg"]]
    usual: dict[int, list[float]] = {}
    for r in days:
        usual.setdefault(date.fromisoformat(r["date"]).weekday(), []).append(r["tonnage_kg"])
    pts = []
    for r in days:
        wd = date.fromisoformat(r["date"]).weekday()
        if r["sleep_min"] is None or len(usual[wd]) < WEEKDAY_MIN:
            continue
        pts.append({"x": round(r["sleep_min"] / 60, 2),
                    "y": round(r["tonnage_kg"] / mean(usual[wd]) - 1, 3), "date": r["date"]})
    return _result(pts)


def build(conn: sqlite3.Connection, cfg: Config, today: date, period_name: str | None = None,
          start: date | None = None, end: date | None = None, x: str = "steps",
          y: str = "burn", by: str = "week") -> dict:
    if x not in METRICS or y not in METRICS:
        raise period.PeriodError("unknown metric")
    if by not in ("week", "day"):
        raise period.PeriodError("by must be week or day")
    if by == "day" and (METRICS[x][3] is None or METRICS[y][3] is None):
        raise period.PeriodError("that metric is weekly only")
    first = load.first_date(conn)
    name, p_start, p_end = period.resolve(period_name, today, first, start, end)
    days = load.daily(conn, today)
    sessions = load.sessions(conn, date(1900, 1, 1))
    prs: list[dict] = []        # records are not a correlation metric
    primary = 28 if 28 in cfg.tdee.windows_days else cfg.tdee.windows_days[0]
    kw = {"kcal_per_kg": cfg.tdee.kcal_per_kg, "tdee_days": primary,
          "tdee_method": cfg.tdee.primary_method}

    w_start, w_wide = window(p_start, p_end, "week")
    week_stats = [(a, period.stats(days, sessions, prs, a, b, **kw))
                  for a, b in complete_weeks(w_start, p_end)]
    d_start, d_wide = window(p_start, p_end, "day")
    sleep_start = w_start   # one dot per workout: use the longer window
    rows = compare.day_rows(days, sessions, min(d_start, sleep_start), p_end, today)
    rows = [r for r in rows if r["date"] < today.isoformat()]   # today is still open

    X, Y = METRICS[x], METRICS[y]
    if by == "week":
        pts = [{"x": X[2](s), "y": Y[2](s), "date": wk.isoformat()} for wk, s in week_stats]
        wide, a = w_wide, w_start
    else:
        pts = [{"x": X[3](r), "y": Y[3](r), "date": r["date"]} for r in rows
               if r["date"] >= d_start.isoformat()]
        wide, a = d_wide, d_start
    pts = [p for p in pts if p["x"] is not None and p["y"] is not None]
    anyp = _result(pts) if x != y else {"points": [], "fit": None}
    return {
        "period": {"name": name, "start": p_start.isoformat(), "end": p_end.isoformat()},
        "metrics": [{"key": k, "label": v[0], "unit": v[1], "daily": v[3] is not None}
                    for k, v in METRICS.items()],
        "weeks_window": {"start": w_start.isoformat(), "wider": w_wide},
        "energy": energy_balance(week_stats),
        "sleep": {**sleep_training([r for r in rows if r["date"] >= sleep_start.isoformat()]),
                  "wider": w_wide},
        "any": {**anyp, "x": x, "y": y, "by": by, "start": a.isoformat(), "wider": wide},
    }
