"""Thin, read-only MacrosFirst Personal API client.

Spec: https://my.macrosfirst.com/openapi.json (checked 2026-12-08).
The API also has write endpoints (goals, nutritional plan). This client deliberately
exposes none of them: POST /v1/nutritional-plan/ would replace an Autopilot plan.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date
from typing import Self

import httpx

from healthdash.http import DEFAULT_POLICY, RetryPolicy, send

BASE_URL = "https://my.macrosfirst.com"
MAX_DAYS_PER_CALL = 62  # documented limit of GET /v1/days


class MacrosFirstClient:
    def __init__(
        self,
        token: str,
        *,
        base_url: str = BASE_URL,
        transport: httpx.BaseTransport | None = None,
        policy: RetryPolicy = DEFAULT_POLICY,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 30.0,
    ):
        if not token:
            raise ValueError("MACROSFIRST_API_KEY is not set (add it to .env)")
        self._http = httpx.Client(
            base_url=base_url,
            headers={"authorization": f"Bearer {token}", "accept": "application/json",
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

    def _get(self, path: str, params: dict | None = None):
        self.requests_made += 1
        return send(self._http, "GET", path, params=params, policy=self._policy,
                    sleep=self._sleep).json()

    # ---- endpoints (read only) -------------------------------------------------------------
    def user(self) -> dict:
        return self._get("/v1/users/")

    def days(self, from_date: date, to_date: date) -> list[dict]:
        """Day details incl. meals and that day's goal. At most 62 days per call."""
        if (to_date - from_date).days + 1 > MAX_DAYS_PER_CALL:
            raise ValueError(f"days() spans more than {MAX_DAYS_PER_CALL} days")
        return self._get("/v1/days", {"from_date": from_date.isoformat(),
                                      "to_date": to_date.isoformat()})

    def summary_days(self, from_date: date, to_date: date) -> list[dict]:
        """Per-day summary incl. weight and MacrosFirst's expenditure estimate."""
        return self._get("/v1/summary/days", {"from_date": from_date.isoformat(),
                                              "to_date": to_date.isoformat()})

    def nutritional_plan(self) -> dict:
        return self._get("/v1/nutritional-plan/")
