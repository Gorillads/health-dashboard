"""Thin Hevy API client: HTTP and pagination only, returns raw dicts.

Spec: https://developers.hevy.com/openapi.json (checked 2026-12-07).
If Hevy changes or drops the API, this is the file to change.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import Self

import httpx

from healthdash.http import DEFAULT_POLICY, RetryPolicy, send

BASE_URL = "https://api.hevyapp.com"
EPOCH = "1970-01-01T00:00:00Z"


class HevyClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = BASE_URL,
        transport: httpx.BaseTransport | None = None,
        policy: RetryPolicy = DEFAULT_POLICY,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 30.0,
    ):
        if not api_key:
            raise ValueError("HEVY_API_KEY is not set (add it to .env)")
        self._http = httpx.Client(
            base_url=base_url,
            headers={"api-key": api_key, "accept": "application/json",
                     "user-agent": "healthdash (personal)"},
            transport=transport,
            timeout=timeout,
        )
        self._policy = policy
        self._sleep = sleep
        self.requests_made = 0

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _get(self, path: str, params: dict | None = None) -> dict:
        self.requests_made += 1
        return send(self._http, "GET", path, params=params, policy=self._policy,
                    sleep=self._sleep).json()

    def _pages(self, path: str, key: str, page_size: int, extra: dict | None = None
               ) -> Iterator[dict]:
        page = 1
        while True:
            body = self._get(path, {"page": page, "pageSize": page_size, **(extra or {})})
            yield from body.get(key) or []
            if page >= int(body.get("page_count") or 0):
                return
            page += 1

    # ---- endpoints -----------------------------------------------------------------
    def workout_count(self) -> int:
        return int(self._get("/v1/workouts/count")["workout_count"])

    def workout_events(self, since: str = EPOCH) -> Iterator[dict]:
        """'updated' events carry the full workout, 'deleted' events carry id + deleted_at."""
        return self._pages("/v1/workouts/events", "events", 10, {"since": since})

    def exercise_templates(self) -> Iterator[dict]:
        return self._pages("/v1/exercise_templates", "exercise_templates", 100)

    def routines(self) -> Iterator[dict]:
        return self._pages("/v1/routines", "routines", 10)

    def body_measurements(self) -> Iterator[dict]:
        return self._pages("/v1/body_measurements", "body_measurements", 10)
