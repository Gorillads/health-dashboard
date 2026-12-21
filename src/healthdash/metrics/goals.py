"""Goal progress for the Overview: goal weight, this week's targets, strength goals.

Pure functions; dashboard.build reads the database and passes the rows in. Everything is
"as of" the period end, so a past period shows the goals as they stood then.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

from healthdash.metrics import calc

RATE_DAYS = 28              # the weight rate for the ETA uses the last 4 weeks of trend
FLAT_KG_PER_WEEK = 0.02     # slower than this counts as not moving
MIN_WEEK_DAYS = 3           # a week with fewer elapsed days is too short; show the one before
STRENGTH_NOW_WEEKS = 4      # "current" e1RM: best of the last 4 weeks
STRENGTH_FIT_WEEKS = 12     # progress rate: straight line through the last 12 weekly bests
STRENGTH_MIN_POINTS = 4


def _trend_on(days: Sequence[dict], d: date) -> float | None:
    """Trend weight on day d, or the last one before it."""
    best = None
    for row in days:
        if row["date"] > d:
            break
        if row.get("trend_kg"):
            best = row["trend_kg"]
    return best


def weight_goal(days: Sequence[dict], plan: dict | None, goal_kg: float | None,
                end: date) -> dict | None:
    """Progress from the plan's start weight to the goal weight, and an ETA at the 4-week
    rate. goal_kg (settings) overrides the MacrosFirst plan target. None if there is no goal."""
    target = goal_kg or (plan or {}).get("target_weight_kg")
    current = _trend_on(days, end)
    if not target or current is None:
        return None
    source = "your settings" if goal_kg else "MacrosFirst plan"
    start_kg = (plan or {}).get("start_weight_kg") if not goal_kg else None
    if not start_kg:
        start_kg = next((d["trend_kg"] for d in days if d.get("trend_kg")), current)
    before = _trend_on(days, end - timedelta(days=RATE_DAYS))
    rate = (current - before) / (RATE_DAYS / 7) if before is not None else None
    left = target - current
    span = target - start_kg
    progress = 1.0 if abs(left) < 0.05 else (
        max(0.0, min(1.0, (current - start_kg) / span)) if span else 0.0)
    out = {"target_kg": round(target, 1), "source": source, "start_kg": round(start_kg, 1),
           "current_kg": round(current, 2), "left_kg": round(left, 2),
           "progress": round(progress, 3),
           "rate_kg_week": round(rate, 3) if rate is not None else None,
           "weeks_to_go": None, "eta": None}
    if abs(left) < 0.05:
        out["status"] = "reached"
    elif rate is None or abs(rate) < FLAT_KG_PER_WEEK:
        out["status"] = "flat"
    elif (rate > 0) == (left > 0):
        weeks = left / rate
        out.update(status="on_track", weeks_to_go=round(weeks, 1),
                   eta=(end + timedelta(days=round(weeks * 7))).isoformat())
    else:
        out["status"] = "away"
    return out


def week_targets(days: Sequence[dict], sessions: Sequence[dict],
                 volume_by_week: dict[str, dict[str, float]], end: date, *,
                 sessions_target: int, tracked: Sequence[str],
                 band: tuple[float, float], calorie_tolerance: float = 0.10) -> dict:
    """Targets for the week holding `end` (Monday weeks), or the week before when fewer
    than MIN_WEEK_DAYS of it have passed."""
    wk = calc.monday(end)
    if (end - wk).days + 1 < MIN_WEEK_DAYS:
        wk -= timedelta(weeks=1)
    last = min(end, wk + timedelta(days=6))
    rows = [d for d in days if wk <= d["date"] <= last]
    logged = [d for d in rows if d.get("kcal_in") is not None]
    vol = volume_by_week.get(wk.isoformat(), {})
    lo, hi = band
    return {
        "week": wk.isoformat(), "days": (last - wk).days + 1,
        "complete": last == wk + timedelta(days=6),
        "logged_days": len(logged),
        "kcal_target_days": sum(1 for d in logged if d.get("kcal_target")),
        "protein_target_days": sum(1 for d in logged if d.get("protein_g") is not None
                                   and d.get("protein_target_g")),
        "protein_days": sum(1 for d in logged if d.get("protein_target_g")
                            and (d.get("protein_g") or 0) >= d["protein_target_g"]),
        "kcal_band_days": sum(1 for d in logged if d.get("kcal_target") and
                              abs(d["kcal_in"] - d["kcal_target"])
                              <= calorie_tolerance * d["kcal_target"]),
        "sessions": sum(1 for s in sessions if wk <= s["date"] <= last),
        "sessions_target": sessions_target,
        "muscles_in_band": sum(1 for m in tracked if lo <= vol.get(m, 0) <= hi),
        "muscles_tracked": len(tracked),
    }


def strength_goals(e1rm: dict[str, list[tuple[str, float]]], goals: dict[str, float],
                   end: date) -> list[dict]:
    """Per main lift with a goal: best e1RM of the last 4 weeks, progress, and weeks to the
    goal at the rate of a straight line through the last 12 weekly bests."""
    out = []
    end_wk = calc.monday(end)
    for lift, goal in goals.items():
        if not goal:
            continue
        pts = [(date.fromisoformat(w), v) for w, v in e1rm.get(lift, []) if w <= end_wk.isoformat()]
        recent = [v for w, v in pts if w > end_wk - timedelta(weeks=STRENGTH_NOW_WEEKS)]
        fit = [(w, v) for w, v in pts if w > end_wk - timedelta(weeks=STRENGTH_FIT_WEEKS)]
        current = max(recent) if recent else None
        row = {"lift": lift, "goal_kg": goal, "current_kg": current, "progress": None,
               "rate_kg_week": None, "weeks_to_go": None, "status": "no_data"}
        if current is not None:
            row["progress"] = round(min(1.0, current / goal), 3)
            if current >= goal:
                row["status"] = "reached"
            elif len(fit) >= STRENGTH_MIN_POINTS:
                # slope over real weeks, not over the number of points
                x0 = fit[0][0]
                xs = [(w - x0).days / 7 for w, _ in fit]
                ys = [v for _, v in fit]
                mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                den = sum((x - mx) ** 2 for x in xs)
                rate = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / den \
                    if den else 0.0
                row["rate_kg_week"] = round(rate, 2)
                if rate > 0.1:
                    row.update(status="on_track", weeks_to_go=round((goal - current) / rate, 1))
                else:
                    row["status"] = "flat"
            else:
                row["status"] = "too_little_data"
        out.append(row)
    return out
