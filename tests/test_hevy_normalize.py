import json

import pytest
from hevy_fake import load_fixture

from healthdash.adapters.hevy import normalize as N


def test_workout_records_from_spec_shaped_fixture():
    w, ex, sets = N.workout_records(load_fixture("workout_full.json"), "Europe/Copenhagen")
    assert w["id"] == "b459cba5-cd6d-463c-abd6-54f8eafcadcb"
    # 23:30 UTC on 6 Dec is 00:30 on 7 Dec in Copenhagen (UTC+1)
    assert w["local_date"] == "2026-12-07"
    assert w["start_time"] == "2026-12-06T23:30:00.000Z"
    assert [e["exercise_template_id"] for e in ex] == ["79D0BB3A", "C6C9B8A0"]
    assert len(sets) == 4
    assert [s["set_type"] for s in sets[:3]] == ["warmup", "normal", "failure"]
    plank = sets[3]
    assert plank["exercise_idx"] == 1 and plank["duration_s"] == 60 and plank["weight_kg"] is None


def test_local_date_in_summer_time():
    w = load_fixture("workout_full.json") | {"start_time": "2026-07-01T22:30:00Z"}
    rec, _, _ = N.workout_records(w, "Europe/Copenhagen")
    assert rec["local_date"] == "2026-07-02"   # UTC+2


@pytest.mark.parametrize("field", ["id", "start_time", "updated_at"])
def test_missing_required_field_raises(field):
    w = load_fixture("workout_full.json")
    w[field] = None
    with pytest.raises(N.HevyParseError):
        N.workout_records(w, "UTC")


def test_timestamp_formats():
    assert N.iso_z(N.parse_ts("2026-01-01T10:00:00Z")) == "2026-01-01T10:00:00.000Z"
    assert N.iso_z(N.parse_ts("2026-01-01T11:00:00+01:00")) == "2026-01-01T10:00:00.000Z"
    assert N.iso_z(N.parse_ts("2026-01-01T10:00:00.5")) == "2026-01-01T10:00:00.500Z"


def test_body_measurements_units_and_nulls():
    rows = N.body_measurement_records(
        {"date": "2026-12-01", "weight_kg": 90.4, "waist": 84, "fat_percent": None,
         "left_calf": 38.5, "picture_url": "https://x"})
    assert {r["type"]: r["value"] for r in rows} == {
        "weight_kg": 90.4, "waist_cm": 84.0, "left_calf_cm": 38.5}


def test_template_record():
    r = N.template_record({"id": "T1", "title": "Squat", "primary_muscle_group": "quadriceps",
                           "secondary_muscle_groups": ["glutes", "hamstrings"],
                           "is_custom": True})
    assert r["primary_muscle"] == "quadriceps" and r["is_custom"] == 1
    assert json.loads(r["secondary_muscles"]) == ["glutes", "hamstrings"]


def test_event_time():
    assert N.event_time({"type": "updated", "workout": {"updated_at": "A"}}) == "A"
    assert N.event_time({"type": "deleted", "id": "x", "deleted_at": "B"}) == "B"
    assert N.event_time({"type": "other"}) is None
