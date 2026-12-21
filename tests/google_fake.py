"""In-memory fake of the Google Health API v4 and Google's token endpoint, following the
discovery document (health.googleapis.com/$discovery/rest?version=v4)."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from urllib.parse import parse_qs

import httpx

ACCESS = "ya29.test-access-token-0001"
REFRESH = "1//test-refresh-token-0001"
CLIENT_JSON = {"installed": {"client_id": "123-abc.apps.googleusercontent.com",
                             "client_secret": "GOCSPX-test-client-secret",
                             "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                             "token_uri": "https://oauth2.googleapis.com/token"}}
MAX = {"total-calories": 14}
FIELD = {"steps": ("steps", "countSum"), "total-calories": ("totalCalories", "kcalSum"),
         "active-energy-burned": ("activeEnergyBurned", "kcalSum")}


def gdate(d: date) -> dict:
    return {"year": d.year, "month": d.month, "day": d.day}


class FakeGoogle:
    def __init__(self):
        self.rollups: dict[str, dict[date, float]] = {k: {} for k in FIELD}
        self.rhr: dict[date, int] = {}
        self.hrv: dict[date, float] = {}
        self.sleeps: list[dict] = []       # {"end": date, "mins": int, "nap": bool}
        self.calls: list[httpx.Request] = []
        self.valid_access = {ACCESS}
        self.reject_next_401 = 0
        self.refresh_ok = True
        self.refreshes = 0

    # ---- token endpoint ------------------------------------------------------------------
    def _token(self, req: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
        if form["grant_type"] == "refresh_token":
            if not self.refresh_ok or form["refresh_token"] != REFRESH:
                return httpx.Response(400, json={"error": "invalid_grant",
                                                 "error_description": "Token has been expired or revoked."})
            self.refreshes += 1
            new = f"ya29.refreshed-{self.refreshes:04d}-xxxxxxxx"
            self.valid_access.add(new)
            return httpx.Response(200, json={"access_token": new, "expires_in": 3599,
                                             "token_type": "Bearer"})
        assert form["grant_type"] == "authorization_code" and form["code_verifier"]
        if form["code"] != "good-code":
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(200, json={
            "access_token": ACCESS, "expires_in": 3599, "refresh_token": REFRESH,
            "refresh_token_expires_in": 604799, "token_type": "Bearer",
            "scope": form.get("scope_override") or (
                "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly "
                "https://www.googleapis.com/auth/googlehealth.sleep.readonly")})

    # ---- API -----------------------------------------------------------------------------
    def handler(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        if req.url.host == "oauth2.googleapis.com":
            return self._token(req)
        auth = req.headers.get("authorization", "")
        if self.reject_next_401:
            self.reject_next_401 -= 1
            return httpx.Response(401, json={"error": {"code": 401}})
        if auth.removeprefix("Bearer ") not in self.valid_access:
            return httpx.Response(401, json={"error": {"code": 401}})
        m = re.fullmatch(r"/v4/users/me/dataTypes/([a-z-]+)/dataPoints(:dailyRollUp)?",
                         req.url.path)
        assert m, req.url.path
        dtype, rollup = m.groups()
        if rollup:
            return self._rollup(dtype, json.loads(req.content))
        return self._list(dtype, dict(req.url.params))

    def _rollup(self, dtype: str, body: dict) -> httpx.Response:
        s, e = (date(**body["range"][k]["date"]) for k in ("start", "end"))
        if (e - s).days > MAX.get(dtype, 90):
            return httpx.Response(400, json={"error": {"message": "range too long"}})
        field, key = FIELD[dtype]
        days = [s + timedelta(days=i) for i in range((e - s).days)]
        size = body["pageSize"]
        offset = int(body.get("pageToken") or 0)
        page = days[offset:offset + size]
        pts = []
        for d in page:
            p = {"civilStartTime": {"date": gdate(d)},
                 "civilEndTime": {"date": gdate(d + timedelta(days=1))}}
            if d in self.rollups[dtype]:
                v = self.rollups[dtype][d]
                p[field] = {key: str(int(v)) if key == "countSum" else v}
            pts.append(p)
        out: dict = {"rollupDataPoints": pts}
        if offset + size < len(days):
            out["nextPageToken"] = str(offset + size)
        return httpx.Response(200, json=out)

    def _list(self, dtype: str, params: dict) -> httpx.Response:
        f = params.get("filter")
        if f:
            lo, hi = re.findall(r'"(\d{4}-\d{2}-\d{2})"', f)
            lo, hi = date.fromisoformat(lo), date.fromisoformat(hi)
        else:                                   # no filter: everything, newest first
            f, lo, hi = f"{dtype.replace('-', '_')}.date >=", date.min, date.max
            if dtype == "sleep":
                f = "sleep.interval.civil_end_time >="
        if dtype == "daily-resting-heart-rate":
            assert f.startswith("daily_resting_heart_rate.date >=")
            pts = [{"dailyRestingHeartRate": {"date": gdate(d), "beatsPerMinute": str(v)}}
                   for d, v in self.rhr.items() if lo <= d < hi]
        elif dtype == "daily-heart-rate-variability":
            pts = [{"dailyHeartRateVariability": {"date": gdate(d),
                                                  "averageHeartRateVariabilityMilliseconds": v}}
                   for d, v in self.hrv.items() if lo <= d < hi]
        elif dtype == "sleep":
            assert f.startswith("sleep.interval.civil_end_time >=")
            pts = [{"name": f"users/me/dataTypes/sleep/dataPoints/{i}", "sleep": {
                "interval": {"civilEndTime": {"date": gdate(s["end"]), "time": {"hours": 7}}},
                "summary": {"minutesAsleep": str(s["mins"])},
                "metadata": {"nap": s["nap"], "mainSleep": not s["nap"]}}}
                for i, s in enumerate(self.sleeps) if lo <= s["end"] < hi]
        else:
            raise AssertionError(dtype)
        size = int(params.get("pageSize") or 1440)
        offset = int(params.get("pageToken") or 0)
        out: dict = {"dataPoints": pts[offset:offset + size]}
        if offset + size < len(pts):
            out["nextPageToken"] = str(offset + size)
        return httpx.Response(200, json=out)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)
