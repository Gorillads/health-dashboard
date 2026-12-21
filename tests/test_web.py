from datetime import date

import pytest
from fastapi.testclient import TestClient

from healthdash.adapters.base import SyncResult
from healthdash.config import Config, Paths
from healthdash.web.app import create_app


@pytest.fixture
def cfg(tmp_path):
    return Config(paths=Paths(data_dir=tmp_path))


def client(cfg, syncers=None, host="127.0.0.1"):
    app = create_app(cfg, syncers=syncers or [], today=lambda: date(2026, 12, 8))
    return TestClient(app, base_url=f"http://{host}:8765")


def test_page_and_assets_served(cfg):
    c = client(cfg)
    r = c.get("/")
    assert r.status_code == 200 and "Health &amp; training" in r.text
    assert c.get("/static/app.js").status_code == 200
    assert c.get("/static/vendor/d3.v7.9.0.min.js").status_code == 200


def test_dashboard_json_on_empty_db(cfg):
    r = client(cfg).get("/api/dashboard")
    assert r.status_code == 200
    body = r.json()
    assert body["today"] == "2026-12-08" and body["daily"] == []


def test_foreign_host_rejected(cfg):
    """DNS rebinding: a page on evil.example resolving to 127.0.0.1 must get nothing."""
    r = client(cfg, host="evil.example").get("/api/dashboard")
    assert r.status_code == 400


def test_sync_requires_header(cfg):
    c = client(cfg)
    assert c.post("/api/sync").status_code == 403


def test_sync_runs_sources_and_reports_errors(cfg):
    def ok(conn):
        return SyncResult("a", upserted=3)

    def bad(conn):
        raise RuntimeError("boom")
    r = client(cfg, syncers=[("A", ok), ("B", bad)]).post("/api/sync",
                                                          headers={"X-Healthdash": "1"})
    assert r.status_code == 200
    res = r.json()["results"]
    assert res[0]["ok"] and res[0]["written"] == 3
    assert not res[1]["ok"] and res[1]["errors"] == ["boom"]


def test_no_api_docs_exposed(cfg):
    c = client(cfg)
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404


def test_dashboard_period_parameters(cfg):
    c = client(cfg)
    assert c.get("/api/dashboard").json()["period"]["name"] == "12w"
    r = c.get("/api/dashboard?week=2026-11-18").json()["period"]      # older links still work
    assert r["name"] == "w2026-11-16" and not r["live"]
    r = c.get("/api/dashboard?period=custom&start=2026-11-30&end=2026-11-01&cmp=yoy").json()
    assert (r["period"]["start"], r["period"]["end"]) == ("2026-11-01", "2026-11-30")
    assert c.get("/api/dashboard?period=nope").status_code == 400
    assert c.get("/api/dashboard?period=4w&cmp=nope").status_code == 400
    assert c.get("/api/dashboard?week=not-a-date").status_code == 422


def test_google_connect_flow(cfg, tmp_path, monkeypatch):
    import json as _json
    from urllib.parse import parse_qs, urlparse

    from google_fake import CLIENT_JSON

    from healthdash.adapters.google_health import oauth
    from healthdash.config import get_secrets

    c = client(cfg)
    assert c.get("/api/dashboard").json()["google"]["configured"] is False
    p = tmp_path / "client.json"
    p.write_text(_json.dumps(CLIENT_JSON))
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_FILE", str(p))
    get_secrets.cache_clear()
    try:
        c = client(cfg)
        g = c.get("/api/dashboard").json()["google"]
        assert g["configured"] is True and g["connected"] is False
        r = c.get("/oauth/google/start", follow_redirects=False)
        assert r.status_code == 302
        q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
        assert q["redirect_uri"] == "http://127.0.0.1:8765/"
        # wrong state is refused and reported, nothing stored
        r = c.get("/?code=x&state=forged", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"
        g = c.get("/api/dashboard").json()["google"]
        assert "state" in g["auth_error"] and not (tmp_path / "google_token.json").exists()
        # correct state: the code is exchanged (exchange stubbed) and the token saved
        monkeypatch.setattr(oauth, "exchange_code", lambda *a, **k: {"refresh_token": "r" * 20,
                                                                    "access_token": "a" * 20})
        r = c.get("/oauth/google/start", follow_redirects=False)
        state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
        c.get(f"/?code=good&state={state}", follow_redirects=False)
        g = c.get("/api/dashboard").json()["google"]
        assert g["connected"] is True and g["auth_error"] is None
    finally:
        get_secrets.cache_clear()
