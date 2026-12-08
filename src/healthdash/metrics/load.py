"""Database reads for the metrics layer. Everything goes through daily_metric_resolved,
so the source-of-truth choice in metric_source is respected everywhere."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

from healthdash.metrics import calc

DAILY_METRICS = ("weight_kg", "kcal_in", "protein_g", "carbs_g", "fat_g", "fiber_g",
                 "water_ml", "kcal_target", "protein_target_g", "carbs_target_g",
                 "fat_target_g", "expenditure_kcal", "steps", "kcal_out", "active_kcal",
                 "resting_hr", "hrv_ms", "sleep_min")
# Running totals for the current day: blanked for today in the live view.
INTAKE = ("kcal_in", "protein_g", "carbs_g", "fat_g", "fiber_g", "water_ml", "steps",
          "kcal_out", "active_kcal")


def daily(conn: sqlite3.Connection, today: date, partial_today: bool = True) -> list[dict]:
    """One dict per date from the first data point to today, with a weight trend.
    Today's intake is dropped when partial_today: the day is still being logged."""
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
    if partial_today and days[-1]["date"] == today:
        for k in INTAKE:
            days[-1][k] = None
    for d, t in zip(days, calc.ema_trend([d["weight_kg"] for d in days]), strict=True):
        d["trend_kg"] = t
    return days


def volume_by_week(conn: sqlite3.Connection, since: date, secondary_weight: float,
                   until: date = date.max) -> dict[str, dict[str, float]]:
    """week (Monday, ISO) -> muscle -> hard sets. Warm-ups excluded."""
    rows = conn.execute(
        """SELECT w.local_date, m.primary_muscle, m.secondary_muscles
           FROM workout_set s
           JOIN workout w ON w.id = s.workout_id
           JOIN workout_exercise e ON e.workout_id = s.workout_id AND e.idx = s.exercise_idx
           LEFT JOIN exercise_muscles m ON m.exercise_template_id = e.exercise_template_id
           WHERE s.set_type != 'warmup' AND w.local_date >= ? AND w.local_date < ?""",
        (since.isoformat(), until.isoformat())).fetchall()
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        wk = calc.monday(date.fromisoformat(r["local_date"])).isoformat()
        sec = json.loads(r["secondary_muscles"]) if r["secondary_muscles"] else []
        for muscle, n in calc.set_volume(r["primary_muscle"], sec, secondary_weight).items():
            bucket = out.setdefault(wk, {})
            bucket[muscle] = bucket.get(muscle, 0) + n
    return out


def e1rm_by_week(conn: sqlite3.Connection, lifts: dict[str, list[str]], since: date,
                 max_reps: int, until: date = date.max) -> dict[str, list[tuple[str, float]]]:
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
                WHERE s.set_type != 'warmup' AND w.local_date >= ? AND w.local_date < ?
                  AND e.title IN ({",".join("?" * len(titles))})""",
            (since.isoformat(), until.isoformat(), *titles)).fetchall()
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


_WORKING_SETS = """
    SELECT w.id, w.local_date, w.start_time, w.end_time, e.title, m.primary_muscle,
           s.weight_kg, s.reps
    FROM workout w
    JOIN workout_set s ON s.workout_id = w.id
    JOIN workout_exercise e ON e.workout_id = s.workout_id AND e.idx = s.exercise_idx
    LEFT JOIN exercise_muscles m ON m.exercise_template_id = e.exercise_template_id
    WHERE s.set_type != 'warmup' AND w.local_date >= ? AND w.local_date < ?
    ORDER BY w.start_time, e.idx, s.idx"""


def _minutes(start: str, end: str | None) -> float | None:
    if not end:
        return None
    m = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60
    return m if 0 < m < 600 else None


def sessions(conn: sqlite3.Connection, since: date, until: date = date.max) -> list[dict]:
    """One dict per workout: date, minutes, working sets and tonnage (kg x reps).
    Exercises mapped to "exclude" (stretching etc.) do not count as sets."""
    out: dict[str, dict] = {}
    rng = (since.isoformat(), until.isoformat())
    for w in conn.execute("SELECT id, local_date, start_time, end_time FROM workout "
                          "WHERE local_date >= ? AND local_date < ?", rng):
        out[w["id"]] = {"date": date.fromisoformat(w["local_date"]),
                        "minutes": _minutes(w["start_time"], w["end_time"]),
                        "working_sets": 0, "tonnage_kg": 0.0}
    for r in conn.execute(_WORKING_SETS, rng):
        if r["primary_muscle"] == "exclude" or r["id"] not in out:
            continue
        o = out[r["id"]]
        o["working_sets"] += 1
        if r["weight_kg"] and r["reps"]:
            o["tonnage_kg"] += r["weight_kg"] * r["reps"]
    return sorted(out.values(), key=lambda s: s["date"])


def rep_ranges(conn: sqlite3.Connection, since: date, until: date = date.max
               ) -> dict[str, int]:
    """Working sets per rep range, strength work only (no cardio or excluded exercises)."""
    out = {name: 0 for _, _, name in calc.REP_RANGES}
    for r in conn.execute(_WORKING_SETS, (since.isoformat(), until.isoformat())):
        if r["primary_muscle"] in calc.NOT_COUNTED:
            continue
        name = calc.rep_range(r["reps"])
        if name:
            out[name] += 1
    return out


def lift_sets(conn: sqlite3.Connection, until: date = date.max) -> list[dict]:
    """All weighted working sets ever, in time order, for PR detection."""
    return [{"date": r["local_date"], "title": r["title"], "weight_kg": r["weight_kg"],
             "reps": r["reps"]}
            for r in conn.execute(_WORKING_SETS, ("0000-01-01", until.isoformat()))
            if r["weight_kg"] and r["reps"] and r["primary_muscle"] not in calc.NOT_COUNTED]


def measurements(conn: sqlite3.Connection, until: date = date.max) -> dict[str, list[dict]]:
    """Hevy body measurements except weight (MacrosFirst is the truth for weight)."""
    out: dict[str, list[dict]] = {}
    for r in conn.execute("SELECT date, type, value FROM body_measurement "
                          "WHERE type != 'weight_kg' AND date < ? ORDER BY date",
                          (until.isoformat(),)):
        out.setdefault(r["type"], []).append({"date": r["date"], "value": r["value"]})
    return out


def first_date(conn: sqlite3.Connection) -> date | None:
    r = conn.execute("""SELECT MIN(d) FROM (SELECT MIN(date) AS d FROM daily_metric
                        UNION ALL SELECT MIN(local_date) FROM workout)""").fetchone()[0]
    return date.fromisoformat(r) if r else None
