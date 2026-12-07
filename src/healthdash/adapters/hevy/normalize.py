"""Pure functions: raw Hevy JSON -> rows. No I/O, so they are easy to test."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo


class HevyParseError(ValueError):
    pass


def parse_ts(value: str) -> datetime:
    """Parse an ISO 8601 timestamp to an aware UTC datetime."""
    if not value:
        raise HevyParseError("empty timestamp")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as e:
        raise HevyParseError(f"bad timestamp {value!r}") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _req(d: dict, key: str, what: str):
    v = d.get(key)
    if v in (None, ""):
        raise HevyParseError(f"{what} missing '{key}'")
    return v


def workout_records(w: dict, tz: str) -> tuple[dict, list[dict], list[dict]]:
    """Return (workout row, exercise rows, set rows)."""
    wid = _req(w, "id", "workout")
    start = parse_ts(_req(w, "start_time", f"workout {wid}"))
    workout = {
        "id": wid,
        "title": w.get("title"),
        "routine_id": w.get("routine_id"),
        "description": w.get("description"),
        "start_time": iso_z(start),
        "end_time": iso_z(parse_ts(w["end_time"])) if w.get("end_time") else None,
        "local_date": start.astimezone(ZoneInfo(tz)).date().isoformat(),
        "updated_at": iso_z(parse_ts(_req(w, "updated_at", f"workout {wid}"))),
        "created_at": iso_z(parse_ts(w["created_at"])) if w.get("created_at") else None,
    }
    exercises, sets = [], []
    for pos, ex in enumerate(w.get("exercises") or []):
        ex_idx = int(ex["index"]) if ex.get("index") is not None else pos
        exercises.append({
            "workout_id": wid,
            "idx": ex_idx,
            "title": ex.get("title"),
            "exercise_template_id": ex.get("exercise_template_id"),
            "superset_id": ex.get("superset_id"),
            "notes": ex.get("notes"),
        })
        for spos, s in enumerate(ex.get("sets") or []):
            sets.append({
                "workout_id": wid,
                "exercise_idx": ex_idx,
                "idx": int(s["index"]) if s.get("index") is not None else spos,
                "set_type": s.get("type") or "normal",
                "weight_kg": s.get("weight_kg"),
                "reps": s.get("reps"),
                "distance_m": s.get("distance_meters"),
                "duration_s": s.get("duration_seconds"),
                "rpe": s.get("rpe"),
                "custom_metric": s.get("custom_metric"),
            })
    return workout, exercises, sets


def template_record(t: dict) -> dict:
    return {
        "id": _req(t, "id", "exercise template"),
        "title": t.get("title"),
        "type": t.get("type"),
        "primary_muscle": t.get("primary_muscle_group"),
        "secondary_muscles": json.dumps(t.get("secondary_muscle_groups") or []),
        "equipment": t.get("equipment"),
        "is_custom": 1 if t.get("is_custom") else 0,
    }


def routine_record(r: dict) -> dict:
    return {
        "id": _req(r, "id", "routine"),
        "title": r.get("title"),
        "folder_id": r.get("folder_id"),
        "updated_at": r.get("updated_at"),
        "created_at": r.get("created_at"),
        "exercise_count": len(r.get("exercises") or []),
    }


# Hevy field -> our measurement type. Fields without a unit suffix are centimetres.
_MEASUREMENT_FIELDS = {
    "weight_kg": "weight_kg", "lean_mass_kg": "lean_mass_kg", "fat_percent": "fat_percent",
    "neck_cm": "neck_cm", "shoulder_cm": "shoulder_cm", "chest_cm": "chest_cm",
    "left_bicep_cm": "left_bicep_cm", "right_bicep_cm": "right_bicep_cm",
    "left_forearm_cm": "left_forearm_cm", "right_forearm_cm": "right_forearm_cm",
    "abdomen": "abdomen_cm", "waist": "waist_cm", "hips": "hips_cm",
    "left_thigh": "left_thigh_cm", "right_thigh": "right_thigh_cm",
    "left_calf": "left_calf_cm", "right_calf": "right_calf_cm",
}


def body_measurement_records(m: dict) -> list[dict]:
    """One row per non-null measurement: {date, type, value}."""
    d = _req(m, "date", "body measurement")
    out = []
    for field, typ in _MEASUREMENT_FIELDS.items():
        v = m.get(field)
        if v is not None:
            out.append({"date": d[:10], "type": typ, "value": float(v)})
    return out


def event_time(ev: dict) -> str | None:
    """Timestamp used to order events and advance the cursor."""
    if ev.get("type") == "updated":
        return (ev.get("workout") or {}).get("updated_at")
    if ev.get("type") == "deleted":
        return ev.get("deleted_at")
    return None
