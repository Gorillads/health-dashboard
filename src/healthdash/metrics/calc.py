"""Pure calculations. No database, no clock: every function gets what it needs."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from statistics import mean

TREND_ALPHA = 0.1


# ---- weight trend ----------------------------------------------------------------------------
def ema_trend(weights: Sequence[float | None], alpha: float = TREND_ALPHA) -> list[float | None]:
    """Exponential moving average per day. Days without a weigh-in carry the trend forward;
    days before the first weigh-in have no trend."""
    out, t = [], None
    for w in weights:
        if w is not None:
            t = w if t is None else t + alpha * (w - t)
        out.append(t)
    return out


def slope(ys: Sequence[float]) -> float:
    """Least-squares slope of ys against 0..n-1 (units per day)."""
    n = len(ys)
    if n < 2:
        raise ValueError("need at least 2 points")
    xm, ym = (n - 1) / 2, mean(ys)
    num = sum((i - xm) * (y - ym) for i, y in enumerate(ys))
    den = sum((i - xm) ** 2 for i in range(n))
    return num / den


# ---- TDEE --------------------------------------------------------------------------------
def bmr_mifflin(weight_kg: float, height_cm: float, age_years: float, sex: str) -> float:
    """Mifflin-St Jeor resting energy expenditure, kcal/day."""
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age_years
    if sex == "male":
        return base + 5
    if sex == "female":
        return base - 161
    raise ValueError("sex must be 'male' or 'female'")


def age_on(birth: date, on: date) -> int:
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def quality(logged: int, weighins: int, window: int) -> str:
    """'good', 'low' or 'none' depending on how much data a window rests on."""
    if logged == 0 or weighins < 2:
        return "none"
    if logged < 0.8 * window or weighins < max(2, window / 7):
        return "low"
    return "good"


WORN_MIN_STEPS = 1000   # a day with fewer steps probably had the watch off part of the day


def worn(d: dict) -> bool:
    return d.get("kcal_out") is not None and (d.get("steps") or 0) >= WORN_MIN_STEPS


def tdee_window(days: Sequence[dict], window: int, kcal_per_kg: float) -> dict:
    """Data-driven estimates for the last `window` entries of `days`
    (each: {date, kcal_in, weight_kg, trend_kg, expenditure_kcal}).
    Intake is averaged over logged days only: an unlogged day is unknown, not zero."""
    w = list(days)[-window:]
    intake = [d["kcal_in"] for d in w if d.get("kcal_in") is not None]
    trend = [d["trend_kg"] for d in w if d.get("trend_kg") is not None]
    weighins = sum(1 for d in w if d.get("weight_kg") is not None)
    mf = [d["expenditure_kcal"] for d in w if d.get("expenditure_kcal") is not None]
    wear = [d["kcal_out"] for d in w if worn(d)]
    out = {"window_days": window, "logged_days": len(intake), "weighins": weighins,
           "quality": quality(len(intake), weighins, window),
           "intake_avg": round(mean(intake)) if intake else None,
           "trend_slope": None, "endpoints": None,
           "macrosfirst": round(mean(mf)) if mf else None,
           "wearable_days": len(wear),
           # wearable needs the watch on at least half the days in the window
           "wearable": round(mean(wear)) if len(wear) >= window / 2 else None,
           "weight_change_kg_per_week": None}
    if intake and len(trend) == len(w) and len(w) >= 2 and out["quality"] != "none":
        per_day = slope(trend)
        out["trend_slope"] = round(mean(intake) - per_day * kcal_per_kg)
        out["endpoints"] = round(mean(intake) - (trend[-1] - trend[0]) / (len(w) - 1)
                                 * kcal_per_kg)
        out["weight_change_kg_per_week"] = round(per_day * 7, 3)
    return out


def tdee_formula(weight_kg: float | None, profile, on: date) -> tuple[int | None, str | None]:
    """BMR x activity factor. Returns (kcal, reason-if-missing)."""
    if not (profile.height_cm and profile.birth_date and profile.sex):
        return None, "fill in [profile] in config.toml"
    if weight_kg is None:
        return None, "no weight yet"
    try:
        age = age_on(date.fromisoformat(profile.birth_date), on)
        return round(bmr_mifflin(weight_kg, profile.height_cm, age, profile.sex)
                     * profile.activity_factor), None
    except ValueError as e:
        return None, f"profile: {e}"


# ---- weeks -------------------------------------------------------------------------------
def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def weekly(days: Sequence[dict], today: date) -> list[dict]:
    """Monday-to-Sunday weeks. Averages over logged days; `complete` = week ended before today."""
    weeks: dict[date, list[dict]] = {}
    for d in days:
        weeks.setdefault(monday(d["date"]), []).append(d)
    out, prev_trend = [], None
    for wk in sorted(weeks):
        ds = weeks[wk]
        logged = [d for d in ds if d.get("kcal_in") is not None]
        trends = [d["trend_kg"] for d in ds if d.get("trend_kg") is not None]
        end_trend = trends[-1] if trends else None
        change = (end_trend - prev_trend) if end_trend is not None and prev_trend else None

        def avg(key, rows=logged):
            vals = [r[key] for r in rows if r.get(key) is not None]
            return round(mean(vals)) if vals else None
        out.append({
            "week": wk.isoformat(),
            "complete": wk + timedelta(days=6) < today,
            "logged_days": len(logged),
            "kcal_avg": avg("kcal_in"), "protein_avg": avg("protein_g"),
            "carbs_avg": avg("carbs_g"), "fat_avg": avg("fat_g"),
            "fiber_avg": avg("fiber_g"), "water_avg": avg("water_ml"),
            "weighins": sum(1 for d in ds if d.get("weight_kg") is not None),
            "steps_avg": avg("steps", [d for d in ds if worn(d)]),
            "kcal_out_avg": avg("kcal_out", [d for d in ds if worn(d)]),
            "worn_days": sum(1 for d in ds if worn(d)),
            "rhr_avg": avg("resting_hr", ds), "hrv_avg": avg("hrv_ms", ds),
            "sleep_avg": avg("sleep_min", ds),
            "kcal_target_avg": avg("kcal_target", ds),
            "protein_target_avg": avg("protein_target_g", ds),
            "trend_end_kg": round(end_trend, 2) if end_trend is not None else None,
            "trend_change_kg": round(change, 2) if change is not None else None,
            "rate_pct": round(change / prev_trend * 100, 2) if change is not None else None,
        })
        if end_trend is not None:
            prev_trend = end_trend
    return out


# ---- training ----------------------------------------------------------------------------
def e1rm_epley(weight_kg: float | None, reps: float | None, max_reps: int = 10) -> float | None:
    if not weight_kg or not reps or reps < 1 or reps > max_reps:
        return None
    return weight_kg if reps == 1 else weight_kg * (1 + reps / 30)


NOT_COUNTED = {"exclude", "cardio", "other", "full_body", None, ""}


def set_volume(primary: str | None, secondary: Sequence[str], secondary_weight: float
               ) -> dict[str, float]:
    """Contribution of one working set to each muscle."""
    if primary in NOT_COUNTED:
        return {}
    out = {primary: 1.0}
    for m in secondary:
        if m not in NOT_COUNTED and m != primary:
            out[m] = out.get(m, 0) + secondary_weight
    return out


REP_RANGES = ((1, 5, "1-5"), (6, 10, "6-10"), (11, 15, "11-15"), (16, None, "16+"))


def rep_range(reps: float | None) -> str | None:
    if not reps or reps < 1:
        return None
    for lo, hi, name in REP_RANGES:
        if reps >= lo and (hi is None or reps <= hi):
            return name
    return None


def weekday_intake(days: Sequence[dict], n_weeks: int = 8) -> list[dict]:
    """Average intake and target per weekday (0 = Monday) over the last n_weeks of complete
    days. Unlogged days are left out, not counted as zero."""
    recent = days[-n_weeks * 7:]
    out = []
    for wd in range(7):
        ds = [d for d in recent if d["date"].weekday() == wd]
        kc = [d["kcal_in"] for d in ds if d.get("kcal_in") is not None]
        tg = [d["kcal_target"] for d in ds if d.get("kcal_target") is not None]
        out.append({"weekday": wd, "kcal_avg": round(mean(kc)) if kc else None,
                    "target_avg": round(mean(tg)) if tg else None, "logged": len(kc)})
    return out


def pr_events(sets: Sequence[dict], max_reps: int = 10) -> list[dict]:
    """New best e1RM per exercise, oldest first. `sets` need date, title, weight_kg, reps and
    must be in time order. The first session of an exercise sets a baseline, not a PR."""
    day_best: dict[tuple[str, str], dict] = {}
    for s in sets:
        v = e1rm_epley(s["weight_kg"], s["reps"], max_reps)
        if v is None:
            continue
        key = (s["title"], s["date"])
        if key not in day_best or v > day_best[key]["e1rm"]:
            day_best[key] = {**s, "e1rm": v}
    best: dict[str, float] = {}
    out = []
    for (title, d), s in sorted(day_best.items(), key=lambda kv: kv[0][1]):
        prev = best.get(title)
        if prev is not None and s["e1rm"] > prev + 0.05:
            out.append({"date": d, "exercise": title, "weight_kg": s["weight_kg"],
                        "reps": s["reps"], "e1rm": round(s["e1rm"], 1),
                        "prev_e1rm": round(prev, 1)})
        best[title] = max(prev or 0, s["e1rm"])
    return out


def training_weeks(sessions: Sequence[dict], today: date, n_weeks: int,
                   last_week: date | None = None) -> list[dict]:
    """Per Monday week, oldest first, ending at last_week (default: this week) and including
    weeks without training."""
    start = (last_week or monday(today)) - timedelta(weeks=n_weeks - 1)
    weeks = {start + timedelta(weeks=i): [] for i in range(n_weeks)}
    for s in sessions:
        wk = monday(s["date"])
        if wk in weeks:
            weeks[wk].append(s)
    out = []
    for wk, ss in weeks.items():
        mins = [s["minutes"] for s in ss if s.get("minutes")]
        out.append({"week": wk.isoformat(), "complete": wk + timedelta(days=6) < today,
                    "sessions": len(ss), "minutes": round(sum(mins)),
                    "avg_minutes": round(mean(mins)) if mins else None,
                    "working_sets": sum(s["working_sets"] for s in ss),
                    "tonnage_kg": round(sum(s["tonnage_kg"] for s in ss))})
    return out


# ---- rules -------------------------------------------------------------------------------
def rule(name: str, status: str, detail: str) -> dict:
    return {"rule": name, "status": status, "detail": detail}


def flag_protein(last7: Sequence[dict], fallback_target: float) -> dict:
    logged = [d for d in last7 if d.get("protein_g") is not None]
    if not logged:
        return rule("Protein", "none", "No food logged in the last 7 days")
    low = [d for d in logged if d["protein_g"] < (d.get("protein_target_g") or fallback_target)]
    return rule("Protein", "warn" if len(low) >= 3 else "ok",
                f"{len(low)} of {len(logged)} logged days below target")


def flag_calories(last7: Sequence[dict], fallback_target: float, tolerance: float = 0.10
                  ) -> dict:
    logged = [d for d in last7 if d.get("kcal_in") is not None]
    if not logged:
        return rule("Calories", "none", "No food logged in the last 7 days")
    avg_in = mean(d["kcal_in"] for d in logged)
    avg_t = mean(d.get("kcal_target") or fallback_target for d in logged)
    diff = (avg_in - avg_t) / avg_t
    return rule("Calories", "warn" if abs(diff) > tolerance else "ok",
                f"Average {avg_in:,.0f} kcal vs target {avg_t:,.0f} ({diff:+.0%})")


def flag_weight_rate(weeks: Sequence[dict], band: tuple[float, float]) -> dict:
    done = [w for w in weeks if w["complete"] and w["rate_pct"] is not None][-2:]
    if len(done) < 2:
        return rule("Weight rate", "none", "Needs 2 complete weeks with weigh-ins")
    outside = [w for w in done if not band[0] <= w["rate_pct"] <= band[1]]
    rates = " and ".join(f"{w['rate_pct']:+.2f}%" for w in done)
    return rule("Weight rate", "warn" if len(outside) == 2 else "ok",
                f"Last 2 weeks {rates} per week (band {band[0]:+.2f} to {band[1]:+.2f}%)")


def flag_strength(e1rm_weeks: dict[str, list[tuple[str, float]]]) -> dict:
    """Stalled when the best of the last 2 weeks is at most 0.5% above the best of
    the 2 weeks that ended 4 weeks earlier. Input: lift -> [(week, best e1RM)]."""
    stalled, checked = [], 0
    for lift, rows in e1rm_weeks.items():
        by_week = dict(rows)
        if not by_week:
            continue
        last = max(date.fromisoformat(w) for w in by_week)
        recent = [by_week.get((last - timedelta(weeks=k)).isoformat()) for k in (0, 1)]
        before = [by_week.get((last - timedelta(weeks=k)).isoformat()) for k in (4, 5)]
        recent, before = [v for v in recent if v], [v for v in before if v]
        if recent and before:
            checked += 1
            if max(recent) <= max(before) * 1.005:
                stalled.append(lift)
    if not checked:
        return rule("Strength progress", "none", "Not enough recent sessions of the main lifts")
    return rule("Strength progress", "warn" if stalled else "ok",
                f"{', '.join(stalled)}: e1RM flat for 4 weeks" if stalled
                else "Main lifts still rising")


def flag_volume(last_week: dict[str, float], tracked: Sequence[str],
                band: tuple[float, float]) -> dict:
    if not last_week:
        return rule("Weekly volume", "none", "No training in the last complete week")
    outside = [f"{m} ({last_week.get(m, 0):g})" for m in tracked
               if not band[0] <= last_week.get(m, 0) <= band[1]]
    return rule("Weekly volume", "warn" if outside else "ok",
                f"Outside {band[0]:g}-{band[1]:g} sets: {', '.join(outside)}" if outside
                else f"All tracked muscles within {band[0]:g}-{band[1]:g} sets")
