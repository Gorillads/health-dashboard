"""Pure functions: raw MacrosFirst JSON -> daily metric rows."""

from __future__ import annotations

import json


class MacrosFirstParseError(ValueError):
    pass


INTAKE = {"calories": "kcal_in", "protein": "protein_g", "carbs": "carbs_g", "fat": "fat_g",
          "fiber": "fiber_g"}
TARGETS = {"calories": "kcal_target", "protein": "protein_target_g", "carbs": "carbs_target_g",
           "fat": "fat_target_g"}


def is_logged(day: dict) -> bool:
    """A day with no food logged comes back as zeros; it must not count as eating nothing."""
    if day.get("meals"):
        return any(m.get("foods") or m.get("calories") for m in day["meals"])
    return any(float(day.get(k) or 0) > 0 for k in ("calories", "protein", "carbs", "fat"))


def day_metrics(day: dict) -> dict[str, float]:
    """From a /v1/days item: intake (only if logged), targets, weight, water, steps."""
    d = day.get("day")
    if not d:
        raise MacrosFirstParseError("day missing 'day'")
    out: dict[str, float] = {}
    if is_logged(day):
        for k, metric in INTAKE.items():
            if day.get(k) is not None:
                out[metric] = float(day[k])
    goal = day.get("goal") or {}
    for k, metric in TARGETS.items():
        if goal.get(k) is not None:
            out[metric] = float(goal[k])
    if day.get("weight") is not None:
        out["weight_kg"] = float(day["weight"])
    if day.get("water"):
        out["water_ml"] = float(day["water"])
    if day.get("steps") is not None:
        out["steps"] = float(day["steps"])
    return out


def summary_metrics(s: dict) -> dict[str, float]:
    """From a /v1/summary/days item: only what /v1/days lacks (expenditure estimate)."""
    if not s.get("date"):
        raise MacrosFirstParseError("summary day missing 'date'")
    exp = s.get("expenditure") or {}
    return {"expenditure_kcal": float(exp["kcal"])} if exp.get("kcal") is not None else {}


def plan_record(p: dict) -> dict:
    return {
        "mode": {0: "autopilot", 1: "copilot", 2: "manual"}.get(p.get("mode"), str(p.get("mode"))),
        "weight_goal": {0: "gain", 1: "lose", 2: "maintain"}.get(p.get("weight_goal")),
        "start_date": p.get("start_date"),
        "start_weight_kg": p.get("start_weight"),
        "target_weight_kg": p.get("target_weight"),
        "weekly_rate_pct": p.get("weekly_weight_change_rate_percentage"),
        "next_check_in_date": p.get("next_check_in_date"),
        "schedule": json.dumps(p.get("schedule") or {}, sort_keys=True),
    }
