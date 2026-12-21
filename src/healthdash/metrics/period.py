"""The period picker: named periods, comparison periods and per-period statistics.

All ranges are inclusive [start, end] dates. Pure functions; the database is read by
dashboard.build, which hands the rows in.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, timedelta
from statistics import mean

from healthdash.metrics import calc

PRESETS = {"week": None, "4w": 28, "12w": 84, "6m": 182, "12m": 365}
DEFAULT = "12w"
COMPARE_MODES = ("prev", "yoy", "none")
YOY_DAYS = 364            # 52 weeks, so weekdays line up
MIN_CHART_WEEKS = 12      # charts show at least this much context
STRIP_WEEKS = 52


class PeriodError(ValueError):
    """The period could not be understood; the message says why."""


def resolve(period: str | None, today: date, first: date | None,
            start: date | None = None, end: date | None = None) -> tuple[str, date, date]:
    """(normalised name, start, end) for a period name.

    Names: week, 4w, 12w, 6m, 12m, all, y2026 (a calendar year), w2026-11-16 (the week
    holding that date), custom (needs start and end). Nothing is allowed past today.
    """
    p = (period or DEFAULT).strip()
    first = first or today
    if p in PRESETS:
        n = PRESETS[p]
        s = calc.monday(today) if n is None else today - timedelta(days=n - 1)
        return p, s, today
    if p == "all":
        return p, min(first, today), today
    if m := re.fullmatch(r"y(\d{4})", p):
        y = int(m.group(1))
        if not 1900 < y <= today.year:
            raise PeriodError(f"year {y} is not in the data range")
        return p, date(y, 1, 1), min(date(y, 12, 31), today)
    if m := re.fullmatch(r"w(\d{4}-\d{2}-\d{2})", p):
        try:
            wk = calc.monday(date.fromisoformat(m.group(1)))
        except ValueError as e:
            raise PeriodError(f"bad week date: {m.group(1)}") from e
        if wk > today:
            raise PeriodError("that week has not started yet")
        return f"w{wk.isoformat()}", wk, min(wk + timedelta(days=6), today)
    if p == "custom":
        if start is None or end is None:
            raise PeriodError("custom needs start and end")
        s, e = sorted((start, end))
        e = min(e, today)
        if s > e:
            raise PeriodError("the custom range starts after today")
        return p, s, e
    raise PeriodError(f"unknown period: {p}")


def compare_range(start: date, end: date, mode: str) -> tuple[date, date] | None:
    """The range to compare with: the same number of days just before, or 52 weeks earlier."""
    if mode == "none":
        return None
    if mode == "yoy":
        return start - timedelta(days=YOY_DAYS), end - timedelta(days=YOY_DAYS)
    if mode == "prev":
        n = (end - start).days + 1
        return start - timedelta(days=n), start - timedelta(days=1)
    raise PeriodError(f"unknown comparison: {mode}")


def chart_start(start: date, end: date) -> date:
    """Charts start at the period's Monday, but show at least MIN_CHART_WEEKS weeks."""
    return min(calc.monday(start), calc.monday(end) - timedelta(weeks=MIN_CHART_WEEKS - 1))


def week_buckets(start: date, end: date) -> list[tuple[date, date]]:
    """Monday weeks covering [start, end], each clipped to the range."""
    out, wk = [], calc.monday(start)
    while wk <= end:
        out.append((max(start, wk), min(end, wk + timedelta(days=6))))
        wk += timedelta(weeks=1)
    return out


def _avg(rows: Sequence[dict], key: str, nd: int = 0) -> float | None:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(mean(vals), nd) if vals else None


def stats(days: Sequence[dict], sessions: Sequence[dict], prs: Sequence[dict],
          start: date, end: date, *, kcal_per_kg: float = 7700, tdee_days: int = 28,
          tdee_method: str = "trend_slope", calorie_tolerance: float = 0.10) -> dict:
    """Everything the tiles and comparisons need for one period.

    `days` are the dashboard's daily rows (date, intake, targets, weight, trend, Google
    metrics) in date order and may reach before `start`: the trend just before the period
    and the TDEE window need them. Averages use only days with data; an unlogged day is
    unknown, not zero.
    """
    upto = [d for d in days if d["date"] <= end]
    rng = [d for d in upto if d["date"] >= start]
    n = (end - start).days + 1
    logged = [d for d in rng if d.get("kcal_in") is not None]
    worn = [d for d in rng if calc.worn(d)]
    ss = [s for s in sessions if start <= s["date"] <= end]

    trend_end = next((d["trend_kg"] for d in reversed(upto) if d.get("trend_kg")), None)
    before = [d for d in upto if d["date"] < start and d.get("trend_kg")]
    trend_start = before[-1]["trend_kg"] if before else next(
        (d["trend_kg"] for d in rng if d.get("trend_kg")), None)
    change = trend_end - trend_start if trend_end and trend_start else None

    in_band = sum(1 for d in logged if d.get("kcal_target")
                  and abs(d["kcal_in"] - d["kcal_target"]) <= calorie_tolerance * d["kcal_target"])
    prot_hit = sum(1 for d in logged if d.get("protein_g") is not None
                   and d.get("protein_target_g") and d["protein_g"] >= d["protein_target_g"])
    t = calc.tdee_window(upto, tdee_days, kcal_per_kg) if len(upto) >= tdee_days else {}
    mins = [s["minutes"] for s in ss if s.get("minutes")]
    sleep = _avg(rng, "sleep_min")
    s_iso, e_iso = start.isoformat(), end.isoformat()
    return {
        "days": n,
        "weight_kg": round(trend_end, 2) if trend_end else None,
        "weight_change_kg": round(change, 2) if change is not None else None,
        "rate_pct_week": round(change / trend_start * 100 / (n / 7), 3)
        if change is not None else None,
        "kcal": _avg(logged, "kcal_in"), "protein_g": _avg(logged, "protein_g"),
        "carbs_g": _avg(logged, "carbs_g"), "fat_g": _avg(logged, "fat_g"),
        "fiber_g": _avg(logged, "fiber_g"), "water_ml": _avg(logged, "water_ml"),
        "kcal_target": _avg(rng, "kcal_target"),
        "logged_days": len(logged), "kcal_in_band_days": in_band,
        "protein_hit_days": prot_hit,
        # Days before a MacrosFirst plan have no target: unknown, not off target.
        "kcal_target_days": sum(1 for d in logged if d.get("kcal_target")),
        "protein_target_days": sum(1 for d in logged if d.get("protein_g") is not None
                                   and d.get("protein_target_g")),
        "tdee": t.get(tdee_method) if t.get(tdee_method) is not None else t.get("trend_slope"),
        "sessions": len(ss), "training_min": round(sum(mins)),
        "avg_session_min": round(mean(mins)) if mins else None,
        "tonnage_kg": round(sum(s["tonnage_kg"] for s in ss)),
        "working_sets": sum(s["working_sets"] for s in ss),
        "prs": sum(1 for p in prs if s_iso <= p["date"] <= e_iso),
        "steps": _avg(worn, "steps"), "kcal_out": _avg(worn, "kcal_out"),
        "worn_days": len(worn),
        "sleep_h": round(sleep / 60, 2) if sleep is not None else None,
        "resting_hr": _avg(rng, "resting_hr", 1), "hrv_ms": _avg(rng, "hrv_ms", 1),
    }


SPARK_KEYS = ("weight_kg", "kcal", "protein_g", "tdee", "sessions", "training_min",
              "tonnage_kg", "prs", "steps", "sleep_h", "resting_hr", "hrv_ms", "carbs_g",
              "fat_g", "kcal_out", "working_sets")


def sparks(days: Sequence[dict], sessions: Sequence[dict], prs: Sequence[dict],
           start: date, end: date, **kw) -> list[dict]:
    """Per-week values of the tile metrics inside the period. A week clipped by the period
    edge has days < 7; totals (sessions, minutes...) are not scaled here."""
    out = []
    for s, e in week_buckets(start, end):
        st = stats(days, sessions, prs, s, e, **kw)
        out.append({"start": s.isoformat(), "days": st["days"],
                    **{k: st[k] for k in SPARK_KEYS}})
    return out


def strip(days: Sequence[dict], sessions: Sequence[dict], today: date,
          n_weeks: int = STRIP_WEEKS) -> list[dict]:
    """The clickable week strip: per Monday, oldest first, one code per day:
    2 trained, 1 food logged, 0 neither, None not yet (future)."""
    trained = {s["date"] for s in sessions}
    logged = {d["date"] for d in days if d.get("kcal_in") is not None}
    this = calc.monday(today)
    out = []
    for k in range(n_weeks - 1, -1, -1):
        wk = this - timedelta(weeks=k)
        codes = []
        for i in range(7):
            d = wk + timedelta(days=i)
            codes.append(None if d > today else 2 if d in trained else 1 if d in logged else 0)
        out.append({"week": wk.isoformat(), "days": codes})
    return out
