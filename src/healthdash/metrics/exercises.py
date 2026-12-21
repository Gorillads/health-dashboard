"""Per-exercise history for the Compare tab and the exercise view on the Training tab.

Working sets only (warm-ups left out). Exercises mapped to "exclude" or "cardio" are not
listed. A session is one exercise within one workout.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from healthdash.config import Config
from healthdash.metrics import calc

MAX_TITLES = 6
HIDDEN = {"exclude", "cardio"}

_SETS = """
    SELECT w.id, w.local_date, w.start_time, e.title, m.primary_muscle, s.weight_kg, s.reps
    FROM workout w
    JOIN workout_set s ON s.workout_id = w.id
    JOIN workout_exercise e ON e.workout_id = s.workout_id AND e.idx = s.exercise_idx
    LEFT JOIN exercise_muscles m ON m.exercise_template_id = e.exercise_template_id
    WHERE s.set_type != 'warmup' {where}
    ORDER BY w.start_time, e.idx, s.idx"""


def catalog(conn: sqlite3.Connection) -> list[dict]:
    """Every exercise with working sets, most sets first."""
    acc: dict[str, dict] = {}
    for r in conn.execute(_SETS.format(where="")):
        if r["primary_muscle"] in HIDDEN:
            continue
        a = acc.setdefault(r["title"], {"title": r["title"], "muscle": r["primary_muscle"],
                                        "workouts": set(), "sets": 0, "last_date": None})
        a["workouts"].add(r["id"])
        a["sets"] += 1
        a["last_date"] = max(a["last_date"] or "", r["local_date"])
    out = [{**a, "sessions": len(a.pop("workouts"))} for a in acc.values()]
    return sorted(out, key=lambda a: (-a["sets"], a["title"]))


def sessions(rows: Sequence[dict], max_reps: int) -> list[dict]:
    """Group set rows (id, local_date, weight_kg, reps; time order) into sessions."""
    out: dict[str, dict] = {}
    for r in rows:
        s = out.setdefault(r["id"], {"date": r["local_date"], "sets": [], "top_kg": None,
                                     "e1rm": None, "volume_kg": 0.0})
        kg, reps = r["weight_kg"], r["reps"]
        s["sets"].append([kg, reps])
        if kg:
            s["top_kg"] = max(s["top_kg"] or 0, kg)
            if reps:
                s["volume_kg"] += kg * reps
        e = calc.e1rm_epley(kg, reps, max_reps)
        if e is not None and (s["e1rm"] is None or e > s["e1rm"]):
            s["e1rm"] = e
    res = []
    for s in out.values():
        s["e1rm"] = round(s["e1rm"], 1) if s["e1rm"] is not None else None
        s["volume_kg"] = round(s["volume_kg"])
        s["n_sets"] = len(s["sets"])
        res.append(s)
    return res


def detail(conn: sqlite3.Connection, cfg: Config, titles: Sequence[str]) -> dict:
    """{title: {sessions, prs, lift, goal_kg}} for up to MAX_TITLES exercises."""
    titles = list(dict.fromkeys(titles))[:MAX_TITLES]
    if not titles:
        return {}
    rows = [dict(r) for r in conn.execute(
        _SETS.format(where=f"AND e.title IN ({','.join('?' * len(titles))})"), titles)]
    max_reps = cfg.training.e1rm_max_reps
    lift_of = {t: lift for lift, ts in cfg.training.main_lifts.items() for t in ts}
    out = {}
    for t in titles:
        mine = [r for r in rows if r["title"] == t and r["primary_muscle"] not in HIDDEN]
        lift = lift_of.get(t)
        prs = calc.pr_events([{"date": r["local_date"], "title": t, "weight_kg": r["weight_kg"],
                               "reps": r["reps"]} for r in mine
                              if r["weight_kg"] and r["reps"]], max_reps)
        out[t] = {"sessions": sessions(mine, max_reps), "prs": prs, "lift": lift,
                  "goal_kg": cfg.goals.strength_e1rm_kg.get(lift) or None if lift else None}
    return out
