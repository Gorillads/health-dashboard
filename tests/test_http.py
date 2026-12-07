import httpx
import pytest

from healthdash.http import ApiError, RetryPolicy, send

POLICY = RetryPolicy(on_rate_limit=(30, 60), on_server_error=(1, 2))


def client_with(responses):
    it = iter(responses)

    def handler(req):
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r
    return httpx.Client(base_url="https://x", transport=httpx.MockTransport(handler),
                        headers={"api-key": "very-secret-key"})


def test_429_waits_and_retries_without_retry_after():
    sleeps = []
    c = client_with([httpx.Response(429), httpx.Response(429), httpx.Response(200, json={})])
    assert send(c, "GET", "/a", policy=POLICY, sleep=sleeps.append).status_code == 200
    assert sleeps == [30, 60]


def test_429_honours_retry_after_if_present():
    sleeps = []
    c = client_with([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200)])
    send(c, "GET", "/a", policy=POLICY, sleep=sleeps.append)
    assert sleeps == [7.0]


def test_5xx_and_transport_errors_retry_then_give_up():
    sleeps = []
    c = client_with([httpx.ConnectError("boom"), httpx.Response(503), httpx.Response(503)])
    with pytest.raises(ApiError) as e:
        send(c, "GET", "/a", policy=POLICY, sleep=sleeps.append)
    assert e.value.status == 503 and sleeps == [1, 2]


def test_401_fails_immediately_and_never_mentions_key():
    sleeps = []
    c = client_with([httpx.Response(401, json={"error": "Unauthorized"})])
    with pytest.raises(ApiError) as e:
        send(c, "GET", "/v1/workouts", policy=POLICY, sleep=sleeps.append)
    assert sleeps == [] and e.value.status == 401
    assert "very-secret-key" not in str(e.value)
    assert "check the API key" in str(e.value)
