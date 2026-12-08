"""Database reads for the metrics layer. Everything goes through daily_metric_resolved,
so the source-of-truth choice in metric_source is respected everywhere."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

from healthdash.metrics import calc

DAILY_METRICS = ("weight_kg", "kcal_in", "protein_g", "carbs_g", "fat_g", "kcal_target",
                 "protein_target_g", "expenditure_kcal", "steps")


def daily(conn: sqlite3.Connection, today: date) -> list[dict]:
    """One dict per date from the first data point to today, with a weight trend.
    Today's intake is dropped: the day is still being logged."""
    rows = conn.execute(
        f"""SELECT date, metric, value FROM daily_metric_resolved
            WHERE metric IN ({",".join("?" * len(DAILY_METRICS))}) AND date <= ?""",
        (*DAILY_METRICS, today.isoformat())).fetchall()
    if not rows:
        return []
    by_date: dict[str, dict] = {}
    for r in rows:
        by_date.setdefault(r["date"], {})[r["metric"]] = r["value"]
    first = date.fromisoformat(min(by_date))
    days = []
    for i in range((today - first).days + 1):
        d = first + timedelta(days=i)
        days.append({"date": d, **{m: None for m in DAILY_METRICS},
                     **by_date.get(d.isoformat(), {})})
    for k in ("kcal_in", "protein_g", "carbs_g", "fat_g"):
        days[-1][k] = None if days[-1]["date"] == today else days[-1][k]
    for d, t in zip(days, calc.ema_trend([d["weight_kg"] for d in days]), strict=True):
        d["trend_kg"] = t
    return days


def volume_by_week(conn: sqlite3.Connection, since: date, secondary_weight: float
                   ) -> dict[str, dict[str, float]]:
    """week (Monday, ISO) -> muscle -> hard sets. Warm-ups excluded."""
    rows = conn.execute(
        """SELECT w.local_date, m.primary_muscle, m.secondary_muscles
           FROM workout_set s
           JOIN workout w ON w.id = s.workout_id
           JOIN workout_exercise e ON e.workout_id = s.workout_id AND e.idx = s.exercise_idx
           LEFT JOIN exercise_muscles m ON m.exercise_template_id = e.exercise_template_id
           WHERE s.set_type != 'warmup' AND w.local_date >= ?""",
        (since.isoformat(),)).fetchall()
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        wk = calc.monday(date.fromisoformat(r["local_date"])).isoformat()
        sec = json.loads(r["secondary_muscles"]) if r["secondary_muscles"] else []
        for muscle, n in calc.set_volume(r["primary_muscle"], sec, secondary_weight).items():
            bucket = out.setdefault(wk, {})
            bucket[muscle] = bucket.get(muscle, 0) + n
    return out


def e1rm_by_week(conn: sqlite3.Connection, lifts: dict[str, list[str]], since: date,
                 max_reps: int) -> dict[str, list[tuple[str, float]]]:
    """lift -> [(week, best e1RM kg)], oldest first. Matches exercises by Hevy title."""
    out: dict[str, list[tuple[str, float]]] = {}
    for lift, titles in lifts.items():
        if not titles:
            continue
        rows = conn.execute(
            f"""SELECT w.local_date, s.weight_kg, s.reps
                FROM workout_set s
                JOIN workout w ON w.id = s.workout_id
                JOIN workout_exercise e ON e.workout_id = s.workout_id
                                       AND e.idx = s.exercise_idx
                WHERE s.set_type != 'warmup' AND w.local_date >= ?
                  AND e.title IN ({",".join("?" * len(titles))})""",
            (since.isoformat(), *titles)).fetchall()
        best: dict[str, float] = {}
        for r in rows:
            v = calc.e1rm_epley(r["weight_kg"], r["reps"], max_reps)
            if v:
                wk = calc.monday(date.fromisoformat(r["local_date"])).isoformat()
                best[wk] = max(best.get(wk, 0), v)
        out[lift] = sorted((w, round(v, 1)) for w, v in best.items())
    return out


def plan(conn: sqlite3.Connection) -> dict | None:
    r = conn.execute("SELECT * FROM nutrition_plan WHERE id = 1").fetchone()
    return dict(r) if r else None


def sync_state(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM sync_state ORDER BY source")]


def exercise_titles(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT DISTINCT title FROM workout_exercise")}
