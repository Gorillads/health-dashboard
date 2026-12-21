"""Settings edited in the app (Settings tab).

config.toml stays the default. A value saved in the app is stored in the app_setting table
and wins over the file, key by key; "reset" deletes the row so the file value applies again.
Only the keys in FIELDS can be edited this way: no secrets, paths or time zone.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import UTC, date, datetime
from typing import Any

from pydantic import ValidationError

from healthdash.config import Config

log = logging.getLogger(__name__)

HEVY_MUSCLES = ["abdominals", "abductors", "adductors", "biceps", "calves", "chest",
                "forearms", "glutes", "hamstrings", "lats", "lower_back", "neck",
                "quadriceps", "shoulders", "traps", "triceps", "upper_back"]
TDEE_METHODS = [("trend_slope", "Trend slope"), ("endpoints", "Endpoints"),
                ("formula", "Formula (Mifflin)"), ("wearable", "Wearable")]
MAX_LIFTS = 12
MAX_TITLES = 20
MAX_NAME = 60


class SettingsError(ValueError):
    """A value the app refuses to save. The message is shown on the page."""


def _f(key, label, kind, help="", **kw) -> dict:
    return {"key": key, "label": label, "kind": kind, "help": help, **kw}


# Sections and fields in the order the Settings tab shows them.
SECTIONS: list[dict] = [
    {"id": "weight", "title": "Weight goal", "fields": [
        _f("goals.weight_kg", "Goal weight", "number", unit="kg", min=30, max=300, step=0.1,
           blank=True, help="Blank uses the MacrosFirst plan's target weight."),
        _f("goals.weight_rate_pct", "Weekly change", "rate", unit="% bodyweight/week",
           min=0, max=1.5, step=0.05,
           help="Gain, lose or maintain, and how fast. 'Use plan' follows MacrosFirst. "
                "Sets the band the weight-rate flag checks."),
        _f("targets.weight_rate_tolerance_pct", "Band width (+/-)", "number",
           unit="% bodyweight/week", min=0, max=1, step=0.05,
           help="How far from the weekly change still counts as on track."),
    ]},
    {"id": "week", "title": "Weekly targets", "fields": [
        _f("goals.sessions_per_week", "Workouts per week", "number", min=0, max=14, step=1),
        _f("training.volume_band", "Hard sets per muscle per week", "pair", unit="sets",
           min=0, max=60, step=1, help="Below the low end or above the high end is flagged."),
        _f("training.tracked_muscles", "Muscles the volume check covers", "muscles"),
    ]},
    {"id": "lifts", "title": "Main lifts and strength goals", "fields": [
        _f("training.main_lifts", "Main lifts", "lifts",
           help="Each lift counts the Hevy exercises listed under it. The goal is an e1RM "
                "in kg; blank or 0 means no goal."),
        _f("goals.strength_e1rm_kg", "Strength goals", "hidden"),
    ]},
    {"id": "food", "title": "Nutrition fallbacks", "fields": [
        _f("targets.calories_kcal", "Calories", "number", unit="kcal/day", min=800,
           max=8000, step=10, help="Used only on days MacrosFirst has no target."),
        _f("targets.protein_g", "Protein", "number", unit="g/day", min=0, max=500, step=1,
           help="Used only on days MacrosFirst has no target."),
    ]},
    {"id": "tdee", "title": "TDEE", "fields": [
        _f("tdee.primary_method", "Main method", "select", options=TDEE_METHODS),
        _f("tdee.kcal_per_kg", "Energy per kg of body weight", "number", unit="kcal/kg",
           min=5000, max=9000, step=50),
    ]},
    {"id": "profile", "title": "Profile (formula TDEE only)", "fields": [
        _f("profile.height_cm", "Height", "number", unit="cm", min=0, max=250, step=1,
           help="0 = not set."),
        _f("profile.birth_date", "Birth date", "date"),
        _f("profile.sex", "Sex (formula variant)", "select",
           options=[("", "Not set"), ("male", "Male"), ("female", "Female")]),
        _f("profile.activity_factor", "Activity factor", "number", min=1.1, max=2.5,
           step=0.025, help="1.2 sedentary, 1.375 light, 1.55 moderate, 1.725 very active."),
    ]},
    {"id": "advanced", "title": "Training details", "fields": [
        _f("training.secondary_muscle_weight", "Secondary muscle counts as", "number",
           unit="of a set", min=0, max=1, step=0.25),
        _f("training.e1rm_max_reps", "e1RM uses sets of at most", "number", unit="reps",
           min=1, max=20, step=1),
    ]},
]
FIELDS: dict[str, dict] = {f["key"]: f for s in SECTIONS for f in s["fields"]}


def _get(cfg: Config, key: str) -> Any:
    section, name = key.split(".")
    v = getattr(getattr(cfg, section), name)
    return list(v) if isinstance(v, tuple) else v


def _num(f: dict, v: Any, *, integer: bool = False) -> float | int:
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise SettingsError(f"{f['label']}: enter a number")
    if not f["min"] <= v <= f["max"]:
        raise SettingsError(f"{f['label']}: must be between {f['min']} and {f['max']}")
    if integer:
        if v != int(v):
            raise SettingsError(f"{f['label']}: must be a whole number")
        return int(v)
    return float(v)


def _name(v: Any, what: str) -> str:
    if not isinstance(v, str) or not v.strip() or len(v.strip()) > MAX_NAME:
        raise SettingsError(f"{what}: 1 to {MAX_NAME} characters")
    return v.strip()


def clean(key: str, v: Any) -> Any:
    """The value to store for key, or SettingsError. Bounds come from FIELDS."""
    f = FIELDS.get(key)
    if f is None:
        raise SettingsError(f"{key} cannot be edited in the app")
    kind = f["kind"]
    if kind == "number":
        if v is None and f.get("blank"):
            return None
        integer = key in ("goals.sessions_per_week", "training.e1rm_max_reps")
        return _num(f, v, integer=integer)
    if kind == "rate":
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int | float) or abs(v) > f["max"]:
            raise SettingsError(f"{f['label']}: at most {f['max']} % per week either way")
        return float(v)
    if kind == "pair":
        if not isinstance(v, list) or len(v) != 2:
            raise SettingsError(f"{f['label']}: enter a low and a high value")
        lo, hi = (_num(f, x) for x in v)
        if lo >= hi:
            raise SettingsError(f"{f['label']}: low must be below high")
        return [lo, hi]
    if kind == "select":
        if v not in {o[0] for o in f["options"]}:
            raise SettingsError(f"{f['label']}: not one of the choices")
        return v
    if kind == "date":
        if v == "":
            return ""
        try:
            d = date.fromisoformat(v)
        except (TypeError, ValueError):
            raise SettingsError(f"{f['label']}: use YYYY-MM-DD") from None
        if not date(1900, 1, 1) <= d <= date.today():
            raise SettingsError(f"{f['label']}: not a plausible date")
        return d.isoformat()
    if kind == "muscles":
        if not isinstance(v, list) or len(v) > 40:
            raise SettingsError(f"{f['label']}: pick from the list")
        return sorted({_name(m, "Muscle") for m in v})
    if kind == "lifts":
        if not isinstance(v, dict) or len(v) > MAX_LIFTS:
            raise SettingsError(f"{f['label']}: at most {MAX_LIFTS} lifts")
        out: dict[str, list[str]] = {}
        for name, titles in v.items():
            n = _name(name, "Lift name")
            if n.lower() in {k.lower() for k in out}:
                raise SettingsError(f"Two lifts are called {n}")
            if not isinstance(titles, list) or not 1 <= len(titles) <= MAX_TITLES:
                raise SettingsError(f"{n}: add at least one Hevy exercise")
            out[n] = list(dict.fromkeys(_name(t, f"{n} exercise") for t in titles))
        return out
    if kind == "hidden":   # goals.strength_e1rm_kg
        if not isinstance(v, dict) or len(v) > MAX_LIFTS:
            raise SettingsError("Strength goals: one per lift")
        out_g = {}
        for name, kg in v.items():
            n = _name(name, "Lift name")
            if kg is None or kg == 0:
                continue
            out_g[n] = _num({"label": f"{n} goal", "min": 1, "max": 1000}, kg)
        return out_g
    raise SettingsError(f"{key}: unknown kind")   # pragma: no cover


def _norm(key: str, v: Any) -> Any:
    """Equal settings compare equal: 0 and blank goal weight, 0 strength goals."""
    if key == "goals.weight_kg":
        return v or None
    if key == "goals.strength_e1rm_kg":
        return {k: float(x) for k, x in (v or {}).items() if x}
    return v


def _apply(cfg: Config, overrides: dict[str, Any]) -> Config:
    raw = cfg.model_dump()
    for key, v in overrides.items():
        section, name = key.split(".")
        raw[section][name] = v
    return Config.model_validate(raw)


def stored(conn: sqlite3.Connection) -> dict[str, Any]:
    """Saved overrides that are still editable keys. Unreadable rows are skipped."""
    out = {}
    for r in conn.execute("SELECT key, value FROM app_setting"):
        if r["key"] not in FIELDS:
            continue
        try:
            out[r["key"]] = json.loads(r["value"])
        except json.JSONDecodeError:
            log.warning("setting %s is not valid JSON; ignored", r["key"])
    return out


def effective(conn: sqlite3.Connection, cfg: Config) -> Config:
    """config.toml with the app's saved values on top. A saved value that no longer fits
    (for example after a config.toml edit) is skipped with a warning, never fatal."""
    ov = stored(conn)
    try:
        return _apply(cfg, ov)
    except ValidationError:
        good: dict[str, Any] = {}
        for k, v in ov.items():
            try:
                _apply(cfg, {**good, k: v})
                good[k] = v
            except ValidationError:
                log.warning("saved setting %s does not fit; using config.toml", k)
        return _apply(cfg, good)


def _check_lift_goals(c: Config) -> None:
    missing = set(c.goals.strength_e1rm_kg) - set(c.training.main_lifts)
    if missing:
        raise SettingsError(f"Strength goal for a lift that is not listed: "
                            f"{', '.join(sorted(missing))}")


def save(conn: sqlite3.Connection, file_cfg: Config, set_: dict[str, Any],
         reset: list[str]) -> Config:
    """Validate and store changes in one transaction. Returns the new effective config."""
    for k in reset:
        if k not in FIELDS:
            raise SettingsError(f"{k} cannot be edited in the app")
    cleaned = {k: clean(k, v) for k, v in set_.items()}
    ov = {k: v for k, v in stored(conn).items() if k not in reset}
    ov.update(cleaned)
    try:
        new = _apply(file_cfg, ov)
    except ValidationError as e:
        raise SettingsError(f"Not saved: {e.errors()[0]['msg']}") from None
    _check_lift_goals(new)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    conn.execute("BEGIN")
    try:
        for k in reset:
            conn.execute("DELETE FROM app_setting WHERE key = ?", (k,))
        for k, v in cleaned.items():
            if _norm(k, v) == _norm(k, _get(file_cfg, k)):   # same as the file: no override needed
                conn.execute("DELETE FROM app_setting WHERE key = ?", (k,))
            else:
                conn.execute("INSERT INTO app_setting (key, value, updated_at) VALUES (?,?,?) "
                             "ON CONFLICT (key) DO UPDATE SET value = excluded.value, "
                             "updated_at = excluded.updated_at", (k, json.dumps(v), now))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return new


def muscles(conn: sqlite3.Connection) -> list[str]:
    seen = set(HEVY_MUSCLES)
    for r in conn.execute("SELECT primary_muscle, secondary_muscles FROM exercise_muscles"):
        if r[0]:
            seen.add(r[0])
        try:
            seen.update(m for m in json.loads(r[1] or "[]") if isinstance(m, str))
        except json.JSONDecodeError:
            pass
    seen.discard("other")
    seen.discard("cardio")
    seen.discard("full_body")
    return sorted(seen)


def payload(conn: sqlite3.Connection, file_cfg: Config) -> dict:
    """What GET /api/settings returns: field descriptions, values and pick lists."""
    from healthdash.metrics import load

    eff = effective(conn, file_cfg)
    saved = stored(conn)
    counts = {r[0]: r[1] for r in conn.execute(
        "SELECT title, COUNT(DISTINCT workout_id) FROM workout_exercise GROUP BY title")}
    plan = load.plan(conn)
    trend = None
    row = conn.execute("SELECT value FROM daily_metric_resolved WHERE metric = 'weight_kg' "
                       "ORDER BY date DESC LIMIT 1").fetchone()
    if row:
        trend = row[0]
    return {
        "sections": SECTIONS,
        "values": {k: _get(eff, k) for k in FIELDS},
        "file": {k: _get(file_cfg, k) for k in FIELDS},
        "overridden": sorted(saved),
        "options": {
            "muscles": muscles(conn),
            "exercises": [{"title": t, "workouts": n}
                          for t, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))],
        },
        "plan": {k: (plan or {}).get(k) for k in
                 ("weight_goal", "target_weight_kg", "weekly_rate_pct")} if plan else None,
        "weight_kg": trend,
    }
