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


def test_dashboard_week_parameter(cfg):
    c = client(cfg)
    assert c.get("/api/dashboard?week=2026-11-18").json()["view"]["week"] == "2026-11-16"
    assert c.get("/api/dashboard").json()["view"]["week"] is None
    assert c.get("/api/dashboard?week=not-a-date").status_code == 422
