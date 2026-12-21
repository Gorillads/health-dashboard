"""Thin, read-only Google Health API v4 client.

Discovery doc: https://health.googleapis.com/$discovery/rest?version=v4 (revision 20261207).
Only the methods healthdash needs are wrapped:
  POST users/me/dataTypes/{type}/dataPoints:dailyRollUp   (civil-date windows)
  GET  users/me/dataTypes/{type}/dataPoints               (list with filter)
Write methods exist in the API and are deliberately not exposed.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from datetime import date
from typing import Self

import httpx

from healthdash.http import DEFAULT_POLICY, ApiError, RetryPolicy, send

BASE_URL = "https://health.googleapis.com/v4/"

# Documented limits for dailyRollUp: range and page size per data type.
SHORT_ROLLUP_TYPES = {"calories-in-heart-rate-zone", "heart-rate", "active-minutes",
                      "total-calories"}


def rollup_max_days(data_type: str) -> int:
    return 14 if data_type in SHORT_ROLLUP_TYPES else 90


def civil(d: date) -> dict:
    return {"date": {"year": d.year, "month": d.month, "day": d.day}}


class GoogleHealthClient:
    def __init__(self, token: Callable[..., str], *, base_url: str = BASE_URL,
                 transport: httpx.BaseTransport | None = None,
                 policy: RetryPolicy = DEFAULT_POLICY,
                 sleep: Callable[[float], None] = time.sleep, timeout: float = 30.0):
        """token(force_refresh=False) returns a valid access token (see oauth.TokenManager)."""
        self._token = token
        self._http = httpx.Client(base_url=base_url, transport=transport, timeout=timeout,
                                  headers={"accept": "application/json",
                                           "user-agent": "healthdash (personal)"})
        self._policy, self._sleep = policy, sleep
        self.requests_made = 0

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _call(self, method: str, path: str, **kw) -> dict:
        for attempt in (0, 1):
            self.requests_made += 1
            hdr = {"authorization": f"Bearer {self._token(force_refresh=attempt == 1)}"}
            try:
                return send(self._http, method, path, headers=hdr, policy=self._policy,
                            sleep=self._sleep, **kw).json()
            except ApiError as e:
                if e.status == 401 and attempt == 0:
                    continue          # access token rejected early: refresh once and retry
                raise
        raise AssertionError("unreachable")

    def daily_rollup(self, data_type: str, start: date, end: date) -> Iterator[dict]:
        """Daily rollups for [start, end) (end exclusive). Range must fit rollup_max_days."""
        if (end - start).days > rollup_max_days(data_type):
            raise ValueError(f"{data_type}: range over {rollup_max_days(data_type)} days")
        body: dict = {"range": {"start": civil(start), "end": civil(end)},
                      "windowSizeDays": 1, "pageSize": rollup_max_days(data_type)}
        while True:
            r = self._call("POST", f"users/me/dataTypes/{data_type}/dataPoints:dailyRollUp",
                           json=body)
            yield from r.get("rollupDataPoints", [])
            if not r.get("nextPageToken"):
                return
            body = {**body, "pageToken": r["nextPageToken"]}

    def list_points_unfiltered(self, data_type: str, page_size: int) -> list[dict]:
        """First page only, newest first, no filter (used by `hd google probe`)."""
        r = self._call("GET", f"users/me/dataTypes/{data_type}/dataPoints",
                       params={"pageSize": page_size})
        return r.get("dataPoints", [])

    def list_points(self, data_type: str, filter_: str, page_size: int | None = None
                    ) -> Iterator[dict]:
        params: dict = {"filter": filter_}
        if page_size:
            params["pageSize"] = page_size
        while True:
            r = self._call("GET", f"users/me/dataTypes/{data_type}/dataPoints", params=params)
            yield from r.get("dataPoints", [])
            if not r.get("nextPageToken"):
                return
            params = {**params, "pageToken": r["nextPageToken"]}
