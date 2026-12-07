"""Muscle group overrides for exercises Hevy has no (useful) muscle group for.

Workflow: `hd hevy muscles-export` writes a CSV of unmapped exercises with suggestions,
you review it, `hd hevy muscles-import` loads it into muscle_map_override.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from pathlib import Path

# Hevy's MuscleGroup enum (developers.hevy.com/openapi.json) plus 'exclude' for exercises
# that should not count towards volume (stretching, mobility, warm-up drills).
MUSCLES = {
    "abdominals", "shoulders", "biceps", "triceps", "forearms", "quadriceps", "hamstrings",
    "calves", "glutes", "abductors", "adductors", "lats", "upper_back", "traps", "lower_back",
    "chest", "cardio", "neck", "full_body", "other",
}
EXCLUDE = "exclude"

# First matching rule wins, so specific patterns come before general ones.
_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    (r"stretch|mobility|foam roll", EXCLUDE, ()),
    (r"crunch|sit[ -]?up|plank|ab wheel|leg raise|knee raise", "abdominals", ()),
    (r"wrist|forearm|reverse curl", "forearms", ()),
    (r"hammer curl", "biceps", ("forearms",)),
    (r"leg curl|hamstring curl", "hamstrings", ()),
    (r"curl", "biceps", ()),
    (r"tricep|pushdown|skull ?crusher|kickback", "triceps", ()),
    (r"lateral raise|side raise", "shoulders", ()),
    (r"reverse fly|rear delt|face pull", "shoulders", ("upper_back",)),
    (r"external rotation|internal rotation", "shoulders", ()),
    (r"fly|flye|pec deck", "chest", ()),
    (r"overhead press|shoulder press|military press|arnold", "shoulders", ("triceps",)),
    (r"bench press|chest press|push[ -]?up|dip", "chest", ("triceps", "shoulders")),
    (r"pulldown|pull[ -]?up|chin[ -]?up", "lats", ("biceps",)),
    (r"\brow\b|rowing", "upper_back", ("lats", "biceps")),
    (r"shrug", "traps", ()),
    (r"leg extension", "quadriceps", ()),
    (r"squat|leg press|lunge|step[ -]?up|hack", "quadriceps", ("glutes",)),
    (r"romanian|rdl|stiff[ -]?leg|good morning", "hamstrings", ("glutes", "lower_back")),
    (r"deadlift", "hamstrings", ("glutes", "lower_back", "quadriceps")),
    (r"hip thrust|glute bridge|glute", "glutes", ("hamstrings",)),
    (r"calf|calves", "calves", ()),
    (r"abduct", "abductors", ()),
    (r"adduct", "adductors", ()),
]

FIELDS = ["exercise_template_id", "title", "primary_muscle", "secondary_muscles", "note"]


def suggest(title: str) -> tuple[str, list[str]] | None:
    t = (title or "").lower()
    for pattern, primary, secondary in _RULES:
        if re.search(pattern, t):
            return primary, list(secondary)
    return None


def unmapped(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Exercises used or known whose primary muscle is missing or 'other', without override."""
    return conn.execute(
        """SELECT exercise_template_id, title FROM exercise_muscles
           WHERE primary_muscle IS NULL OR primary_muscle IN ('', 'other')
           ORDER BY title""").fetchall()


def export_csv(conn: sqlite3.Connection, path: Path) -> int:
    """Write unmapped exercises (plus existing overrides, to edit) with suggestions."""
    rows = []
    for r in unmapped(conn):
        s = suggest(r["title"])
        rows.append({"exercise_template_id": r["exercise_template_id"], "title": r["title"],
                     "primary_muscle": s[0] if s else "",
                     "secondary_muscles": ",".join(s[1]) if s else "",
                     "note": "suggested, please check" if s else "no suggestion, please fill in"})
    for r in conn.execute(
            """SELECT o.exercise_template_id, t.title, o.primary_muscle, o.secondary_muscles,
                      o.note FROM muscle_map_override o
               LEFT JOIN exercise_template t ON t.id = o.exercise_template_id
               ORDER BY t.title"""):
        rows.append({"exercise_template_id": r["exercise_template_id"], "title": r["title"],
                     "primary_muscle": r["primary_muscle"],
                     "secondary_muscles": ",".join(json.loads(r["secondary_muscles"])),
                     "note": r["note"] or ""})
    path.parent.mkdir(parents=True, exist_ok=True)
    # ';' so Excel with Danish regional settings opens it in columns; BOM for Excel UTF-8.
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, FIELDS, delimiter=";")
        w.writeheader()
        w.writerows(rows)
    return len(rows)


class OverrideError(ValueError):
    pass


def read_csv(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    delim = ";" if text.splitlines()[0].count(";") >= text.splitlines()[0].count(",") else ","
    out, errors = [], []
    for n, row in enumerate(csv.DictReader(text.splitlines(), delimiter=delim), start=2):
        tid = (row.get("exercise_template_id") or "").strip()
        primary = (row.get("primary_muscle") or "").strip().lower()
        if not tid or not primary:
            continue  # unfilled rows are skipped, not errors
        secondary = [s.strip().lower() for s in re.split(r"[,|+]", row.get("secondary_muscles")
                                                        or "") if s.strip()]
        bad = [m for m in [primary, *secondary] if m not in MUSCLES | {EXCLUDE}]
        if primary == EXCLUDE and secondary:
            bad.append("(exclude takes no secondary muscles)")
        if bad:
            errors.append(f"line {n} ({row.get('title') or tid}): unknown {', '.join(bad)}")
            continue
        out.append({"exercise_template_id": tid, "primary_muscle": primary,
                    "secondary_muscles": json.dumps(secondary),
                    "note": (row.get("note") or "").strip() or None})
    if errors:
        raise OverrideError("\n".join(errors) + "\nValid muscles: "
                            + ", ".join(sorted(MUSCLES | {EXCLUDE})))
    return out


def import_csv(conn: sqlite3.Connection, path: Path) -> int:
    rows = read_csv(path)  # validates everything before writing anything
    from healthdash.db import transaction
    with transaction(conn):
        conn.executemany(
            """INSERT INTO muscle_map_override
                 (exercise_template_id, primary_muscle, secondary_muscles, note)
               VALUES (:exercise_template_id, :primary_muscle, :secondary_muscles, :note)
               ON CONFLICT (exercise_template_id) DO UPDATE SET
                 primary_muscle = excluded.primary_muscle,
                 secondary_muscles = excluded.secondary_muscles,
                 note = excluded.note""", rows)
    return len(rows)
