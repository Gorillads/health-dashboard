"""Diagnose empty Google Health data: what the sign-in granted, and what Google returns per
data type with and without the date filter sync uses. Prints dates and counts only."""

from __future__ import annotations

from datetime import date, timedelta
from itertools import islice

from healthdash.adapters.google_health import normalize as N
from healthdash.adapters.google_health.oauth import SCOPES
from healthdash.http import ApiError

# data type -> (filter template over [start, end), date reader)
LIST_TYPES = {
    "sleep": ('sleep.interval.civil_end_time >= "{a}" AND sleep.interval.civil_end_time < "{b}"',
              lambda p: N.civil_date(((p.get("sleep") or {}).get("interval") or {})
                                     .get("civilEndTime"))),
    "daily-resting-heart-rate": (
        'daily_resting_heart_rate.date >= "{a}" AND daily_resting_heart_rate.date < "{b}"',
        lambda p: N.civil_date((p.get("dailyRestingHeartRate") or {}).get("date"))),
    "daily-heart-rate-variability": (
        'daily_heart_rate_variability.date >= "{a}" AND daily_heart_rate_variability.date < "{b}"',
        lambda p: N.civil_date((p.get("dailyHeartRateVariability") or {}).get("date"))),
}
SAMPLE = 25


def scope_report(token: dict | None) -> list[tuple[str, bool | None]]:
    """(short scope name, granted?) per scope; None when the token has no scope record."""
    granted = set(((token or {}).get("scope") or "").split()) or None
    return [(s.rsplit(".", 2)[-2], None if granted is None else s in granted) for s in SCOPES]


def _probe(client, dtype: str, flt: str | None, read) -> dict:
    try:
        pts = list(islice(client.list_points(dtype, flt, page_size=SAMPLE)
                          if flt else client.list_points_unfiltered(dtype, SAMPLE), SAMPLE))
    except ApiError as e:
        return {"error": f"HTTP {e.status}" if e.status else str(e)}
    days = []
    for p in pts:
        try:
            days.append(read(p))
        except N.GoogleHealthParseError:
            pass
    return {"n": len(pts), "dated": len(days), "newest": max(days, default=None),
            "oldest": min(days, default=None),
            "keys": sorted({k for p in pts for k in p if k not in ("name", "dataSource")})}


def run(client, today: date, days: int = 30) -> list[dict]:
    a, b = today - timedelta(days=days), today + timedelta(days=1)
    out = []
    for dtype, (tmpl, read) in LIST_TYPES.items():
        out.append({"type": dtype,
                    "filtered": _probe(client, dtype, tmpl.format(a=a, b=b), read),
                    "unfiltered": _probe(client, dtype, None, read)})
    return out


def describe(r: dict) -> str:
    if "error" in r:
        return r["error"]
    if not r["n"]:
        return "0 records"
    span = f", {r['oldest']} to {r['newest']}" if r["newest"] else ", no readable dates"
    extra = "" if r["dated"] == r["n"] else f" (fields seen: {', '.join(r['keys'])})"
    more = "+" if r["n"] >= SAMPLE else ""
    return f"{r['n']}{more} records{span}{extra}"
