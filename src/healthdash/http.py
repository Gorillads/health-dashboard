"""Shared HTTP request loop with retries. Never logs or raises with request headers."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)


class ApiError(Exception):
    """A request failed for good. Holds status and path only (no headers, no secrets)."""

    def __init__(self, status: int | None, method: str, path: str, detail: str = ""):
        self.status = status
        self.path = path
        msg = f"{method} {path} failed" + (f" with HTTP {status}" if status else "")
        super().__init__(msg + (f": {detail}" if detail else ""))


@dataclass(frozen=True)
class RetryPolicy:
    # Waits (seconds) before each retry; the number of entries is the number of retries.
    on_rate_limit: tuple[float, ...] = (30, 60, 120, 300)
    on_server_error: tuple[float, ...] = (1, 2, 4, 8, 16)


DEFAULT_POLICY = RetryPolicy()


def send(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    params: dict | None = None,
    json: dict | None = None,
    data: dict | None = None,
    headers: dict | None = None,
    policy: RetryPolicy = DEFAULT_POLICY,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """Send a request, retrying 429, 5xx and transport errors per policy."""
    rl_tries = se_tries = 0
    while True:
        try:
            resp = client.request(method, path, params=params, json=json, data=data,
                                  headers=headers)
        except httpx.TransportError as e:
            if se_tries >= len(policy.on_server_error):
                raise ApiError(None, method, path, type(e).__name__) from None
            wait = policy.on_server_error[se_tries]
            se_tries += 1
            log.warning("%s %s: %s, retrying in %ss", method, path, type(e).__name__, wait)
            sleep(wait)
            continue

        if resp.status_code == 429:
            if rl_tries >= len(policy.on_rate_limit):
                raise ApiError(429, method, path, "rate limit, retries exhausted")
            wait = _retry_after(resp) or policy.on_rate_limit[rl_tries]
            rl_tries += 1
            log.warning("%s %s: rate limited, waiting %ss", method, path, wait)
            sleep(wait)
            continue

        if resp.status_code >= 500:
            if se_tries >= len(policy.on_server_error):
                raise ApiError(resp.status_code, method, path, "server error, retries exhausted")
            wait = policy.on_server_error[se_tries]
            se_tries += 1
            log.warning("%s %s: HTTP %s, retrying in %ss", method, path, resp.status_code, wait)
            sleep(wait)
            continue

        if resp.status_code >= 400:
            hint = {401: "check the API key", 403: "check the API key / subscription"}.get(
                resp.status_code, resp.text[:200])
            raise ApiError(resp.status_code, method, path, hint)
        return resp


def _retry_after(resp: httpx.Response) -> float | None:
    v = resp.headers.get("Retry-After")
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None
