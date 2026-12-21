"""The Compare tab: two freely chosen periods side by side.

Each period gets the same statistics as the period picker (period.stats) plus one row per
day, so the page can draw A and B on a shared "day 1, day 2, ..." axis.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from healthdash.config import Config
from healthdash.metrics import calc, load, period
from healthdash.metrics.period import PeriodError

MAX_DAYS = 400        # a period longer than this is refused (the page offers up to a year)
DAY_KEYS = ("kcal_in", "kcal_target", "protein_g", "carbs_g", "fat_g", "trend_kg", "weight_kg", "steps",
            "kcal_out", "resting_hr", "hrv_ms", "sleep_min")


def check_range(start: date, end: date, today: date) -> tuple[date, date]:
    if start > end:
        raise PeriodError("a period must start before it ends")
    if start > today:
        raise PeriodError("that period has not started yet")
    end = min(end, today)
    if (end - start).days + 1 > MAX_DAYS:
        raise PeriodError(f"a period can be at most {MAX_DAYS} days")
    return start, end


def day_rows(days: list[dict], sessions: list[dict], start: date, end: date,
             today: date) -> list[dict]:
    """One row per date in [start, end], with that day's training summed over workouts.
    Days after the data ends still get a row, so A and B line up by position."""
    by_date: dict[date, dict] = {}
    for s in sessions:
        if start <= s["date"] <= end:
            t = by_date.setdefault(s["date"], {"train_min": 0.0, "tonnage_kg": 0.0,
                                               "sets": 0, "workouts": 0})
            t["train_min"] += s.get("minutes") or 0
            t["tonnage_kg"] += s["tonnage_kg"]
            t["sets"] += s["working_sets"]
            t["workouts"] += 1
    known = {d["date"]: d for d in days}
    out = []
    for i in range((end - start).days + 1):
        d = date.fromordinal(start.toordinal() + i)
        row = known.get(d, {})
        t = by_date.get(d)
        out.append({
            "date": d.isoformat(),
            **{k: row.get(k) for k in DAY_KEYS},
            # A day before today without a workout trained zero; today is still open.
            "train_min": round(t["train_min"]) if t else (0 if d < today else None),
            "tonnage_kg": round(t["tonnage_kg"]) if t else (0 if d < today else None),
            "sets": t["sets"] if t else (0 if d < today else None),
            "workouts": t["workouts"] if t else (0 if d < today else None),
        })
    return out


def build(conn: sqlite3.Connection, cfg: Config, today: date,
          a: tuple[date, date], b: tuple[date, date]) -> dict:
    ranges = {"a": check_range(*a, today), "b": check_range(*b, today)}
    days = load.daily(conn, today)
    sessions = load.sessions(conn, date(1900, 1, 1))
    prs = calc.pr_events(load.lift_sets(conn), cfg.training.e1rm_max_reps)
    primary = 28 if 28 in cfg.tdee.windows_days else cfg.tdee.windows_days[0]
    kw = {"kcal_per_kg": cfg.tdee.kcal_per_kg, "tdee_days": primary,
          "tdee_method": cfg.tdee.primary_method}
    out: dict = {"today": today.isoformat()}
    for key, (s, e) in ranges.items():
        out[key] = {"start": s.isoformat(), "end": e.isoformat(),
                    "stats": period.stats(days, sessions, prs, s, e, **kw),
                    "days": day_rows(days, sessions, s, e, today)}
    return out
