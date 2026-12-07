import json

import pytest

from healthdash.adapters.hevy import muscles as M


@pytest.mark.parametrize("title,primary,secondary", [
    ("Bicep Curl (Cable, SDU)", "biceps", []),
    ("Hammer Curl (Cable, SDU)", "biceps", ["forearms"]),
    ("Cable Crunch (SDU)", "abdominals", []),
    ("Chest Fly (Cable)", "chest", []),
    ("Incline Bench Press (Cable)", "chest", ["triceps", "shoulders"]),
    ("Lateral Raise (Cable, SDU)", "shoulders", []),
    ("Lat Pulldown - Wide Grip (Cable, SDU)", "lats", ["biceps"]),
    ("Overhead Press (Cable)", "shoulders", ["triceps"]),
    ("Reverse Fly (Machine, SDU)", "shoulders", ["upper_back"]),
    ("Seated Palms Down Wrist Curl (Dumbbell)", "forearms", []),
    ("Seated Row (Cable, SDU)", "upper_back", ["lats", "biceps"]),
    ("Shoulder External Rotation (Cable)", "shoulders", []),
    ("Stretching", "exclude", []),
    ("Triceps Pushdown (Cable - Straight Bar, SDU)", "triceps", []),
    ("Lying Leg Curl (Machine)", "hamstrings", []),
    ("Romanian Deadlift (Barbell)", "hamstrings", ["glutes", "lower_back"]),
])
def test_suggestions(title, primary, secondary):
    assert M.suggest(title) == (primary, secondary)


def test_no_suggestion_for_unknown():
    assert M.suggest("Zercher Carry") is None


@pytest.fixture
def seeded(conn):
    conn.executemany(
        "INSERT INTO exercise_template (id, title, primary_muscle, secondary_muscles, is_custom,"
        " fetched_at) VALUES (?, ?, ?, '[]', 1, 'now')",
        [("A", "Bicep Curl (Cable, SDU)", "other"), ("B", "Stretching", None),
         ("C", "Zercher Carry", "other"), ("D", "Bench Press (Barbell)", "chest")])
    return conn


def test_export_edit_import_roundtrip(seeded, tmp_path):
    path = tmp_path / "o.csv"
    assert M.export_csv(seeded, path) == 3                     # A, B, C; D is mapped
    text = path.read_text(encoding="utf-8-sig")
    assert text.splitlines()[0] == ";".join(M.FIELDS)
    # user fills in C, leaves the suggestions as they are
    path.write_text(text.replace("C;Zercher Carry;;;", "C;Zercher Carry;full_body;;"),
                    encoding="utf-8-sig")
    assert M.import_csv(seeded, path) == 3
    assert M.unmapped(seeded) == []
    row = seeded.execute("SELECT primary_muscle, secondary_muscles FROM exercise_muscles "
                         "WHERE exercise_template_id='A'").fetchone()
    assert row[0] == "biceps" and json.loads(row[1]) == []
    assert seeded.execute("SELECT primary_muscle FROM exercise_muscles "
                          "WHERE exercise_template_id='B'").fetchone()[0] == "exclude"
    # re-export includes overrides for editing
    assert M.export_csv(seeded, path) == 3


def test_unfilled_rows_skipped(seeded, tmp_path):
    path = tmp_path / "o.csv"
    M.export_csv(seeded, path)
    assert M.import_csv(seeded, path) == 2                     # C had no suggestion
    assert [r[1] for r in M.unmapped(seeded)] == ["Zercher Carry"]


def test_invalid_muscle_rejects_whole_file(seeded, tmp_path):
    path = tmp_path / "o.csv"
    path.write_text("exercise_template_id,title,primary_muscle,secondary_muscles,note\n"
                    "A,Curl,biceps,,\nC,Carry,armz,,\n", encoding="utf-8")   # comma CSV works too
    with pytest.raises(M.OverrideError, match="armz"):
        M.import_csv(seeded, path)
    assert seeded.execute("SELECT COUNT(*) FROM muscle_map_override").fetchone()[0] == 0
