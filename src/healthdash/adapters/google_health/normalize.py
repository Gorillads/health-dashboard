"""Google Health API JSON -> daily metrics. Pure functions; field names from the v4
discovery document. int64 values arrive as strings."""

from __future__ import annotations

from datetime import date


class GoogleHealthParseError(ValueError):
    pass


def civil_date(cd: dict | None) -> date:
    """CivilDateTime {"date": {...}} or Date {"year", "month", "day"} -> date."""
    d = (cd or {}).get("date", cd) or {}
    try:
        return date(int(d["year"]), int(d["month"]), int(d["day"]))
    except (KeyError, TypeError, ValueError):
        raise GoogleHealthParseError(f"bad civil date: {cd!r}") from None


# dailyRollUp data type -> (field in DailyRollupDataPoint, value key, our metric)
ROLLUPS = {
    "steps": ("steps", "countSum", "steps"),
    "total-calories": ("totalCalories", "kcalSum", "kcal_out"),
    "active-energy-burned": ("activeEnergyBurned", "kcalSum", "active_kcal"),
}


def rollup_value(data_type: str, point: dict) -> tuple[date, float | None]:
    field, key, _ = ROLLUPS[data_type]
    d = civil_date(point.get("civilStartTime"))
    v = (point.get(field) or {}).get(key)
    return d, (float(v) if v is not None else None)


def resting_hr(point: dict) -> tuple[date, float]:
    r = point.get("dailyRestingHeartRate") or {}
    if r.get("beatsPerMinute") is None:
        raise GoogleHealthParseError("dailyRestingHeartRate without beatsPerMinute")
    return civil_date(r.get("date")), float(r["beatsPerMinute"])


def hrv(point: dict) -> tuple[date, float | None]:
    r = point.get("dailyHeartRateVariability") or {}
    v = r.get("averageHeartRateVariabilityMilliseconds")
    return civil_date(r.get("date")), (float(v) if v is not None else None)


def sleep_session(point: dict) -> tuple[date, float, bool] | None:
    """(wake-up date, minutes asleep, is_nap). None for sessions without a summary."""
    s = point.get("sleep") or {}
    mins = (s.get("summary") or {}).get("minutesAsleep")
    if mins is None:
        return None
    end = (s.get("interval") or {}).get("civilEndTime")
    meta = s.get("metadata") or {}
    return civil_date(end), float(mins), bool(meta.get("nap"))


def sleep_by_day(points: list[dict]) -> dict[date, float]:
    """Minutes asleep per wake-up date, naps left out."""
    out: dict[date, float] = {}
    for p in points:
        r = sleep_session(p)
        if r and not r[2]:
            out[r[0]] = out.get(r[0], 0) + r[1]
    return out
