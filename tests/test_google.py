import base64
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from google_fake import ACCESS, CLIENT_JSON, REFRESH, FakeGoogle

from healthdash.adapters.google_health import normalize as N
from healthdash.adapters.google_health import oauth
from healthdash.adapters.google_health.client import GoogleHealthClient
from healthdash.adapters.google_health.sync import GoogleHealthAdapter, chunks
from healthdash.http import RetryPolicy
from healthdash.logging_setup import redact

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 8)
FAST = RetryPolicy(on_rate_limit=(0,), on_server_error=(0,))


@pytest.fixture
def client_file(tmp_path):
    p = tmp_path / "client.json"
    p.write_text(json.dumps(CLIENT_JSON))
    return p


def connected_store(tmp_path, **over):
    store = oauth.TokenStore(tmp_path / "data" / "google_token.json")
    tok = {"access_token": ACCESS, "expires_at": (NOW + timedelta(minutes=30)).isoformat(),
           "refresh_token": REFRESH,
           "refresh_expires_at": (NOW + timedelta(days=5)).isoformat()} | over
    store.save(tok)
    return store


def make(tmp_path, client_file, fake, **tok_over):
    tm = oauth.TokenManager(oauth.load_client(client_file), connected_store(tmp_path, **tok_over),
                            transport=fake.transport(), now=lambda: NOW)
    gc = GoogleHealthClient(tm.access_token, transport=fake.transport(), policy=FAST,
                            sleep=lambda s: None)
    return tm, gc, GoogleHealthAdapter(gc, now=lambda: NOW, backfill_days=40)


# ---- oauth -------------------------------------------------------------------------------
def test_load_client_variants(tmp_path, client_file):
    c = oauth.load_client(client_file)
    assert c.client_id.startswith("123-") and c.token_uri == oauth.TOKEN_URI
    assert "GOCSPX-test-client-secret" not in redact("x GOCSPX-test-client-secret y")
    web = tmp_path / "web.json"
    web.write_text(json.dumps({"web": CLIENT_JSON["installed"]}))
    assert oauth.load_client(web).client_id == c.client_id
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    with pytest.raises(oauth.OAuthError, match="client_id"):
        oauth.load_client(bad)
    with pytest.raises(oauth.OAuthError, match="not found"):
        oauth.load_client(tmp_path / "missing.json")


def test_pkce_and_auth_url(client_file):
    v, ch = oauth.pkce_pair()
    assert 43 <= len(v) <= 128
    assert ch == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")
    url = oauth.auth_url(oauth.load_client(client_file), "http://127.0.0.1:8765/", "st", ch)
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert q["code_challenge_method"] == "S256" and q["access_type"] == "offline"
    assert q["redirect_uri"] == "http://127.0.0.1:8765/" and q["state"] == "st"
    assert set(q["scope"].split()) == set(oauth.SCOPES)
    assert all(s.endswith(".readonly") for s in oauth.SCOPES)


def test_exchange_code_records_expiry_and_missing_scopes(client_file):
    fake = FakeGoogle()
    tok = oauth.exchange_code(oauth.load_client(client_file), "good-code",
                              "http://127.0.0.1:1/", "v" * 50, transport=fake.transport(),
                              now=NOW)
    assert tok["refresh_token"] == REFRESH
    assert tok["refresh_expires_at"] == (NOW + timedelta(seconds=604799)).isoformat()
    assert tok["missing_scopes"] == ["health_metrics_and_measurements.readonly"]
    assert REFRESH not in redact(f"token {REFRESH}")
    with pytest.raises(oauth.ReauthRequired):
        oauth.exchange_code(oauth.load_client(client_file), "bad", "http://127.0.0.1:1/",
                            "v" * 50, transport=fake.transport())


def test_status():
    assert oauth.status(None)["connected"] is False
    tok = {"refresh_token": "r", "refresh_expires_at": (NOW + timedelta(days=2)).isoformat()}
    assert oauth.status(tok, NOW) == {"connected": True, "days_left": 2.0,
                                      "refresh_expires_at": tok["refresh_expires_at"]}
    assert oauth.status(tok, NOW + timedelta(days=3))["connected"] is False
    assert oauth.status({"refresh_token": "r"}, NOW)["days_left"] is None


def test_token_manager_refreshes_and_persists(tmp_path, client_file):
    fake = FakeGoogle()
    store = connected_store(tmp_path, expires_at=(NOW - timedelta(minutes=1)).isoformat())
    tm = oauth.TokenManager(oauth.load_client(client_file), store, transport=fake.transport(),
                            now=lambda: NOW)
    a = tm.access_token()
    assert a.startswith("ya29.refreshed-") and fake.refreshes == 1
    assert tm.access_token() == a and fake.refreshes == 1          # cached while fresh
    saved = store.load()
    assert saved["access_token"] == a and saved["refresh_token"] == REFRESH
    assert saved["refresh_expires_at"] == (NOW + timedelta(days=5)).isoformat()  # kept


def test_token_manager_expired_or_revoked(tmp_path, client_file):
    fake = FakeGoogle()
    store = connected_store(tmp_path, refresh_expires_at=(NOW - timedelta(hours=1)).isoformat())
    tm = oauth.TokenManager(oauth.load_client(client_file), store, transport=fake.transport(),
                            now=lambda: NOW)
    with pytest.raises(oauth.ReauthRequired, match="expired"):
        tm.access_token()
    fake.refresh_ok = False
    store = connected_store(tmp_path, expires_at=(NOW - timedelta(minutes=1)).isoformat())
    tm = oauth.TokenManager(oauth.load_client(client_file), store, transport=fake.transport(),
                            now=lambda: NOW)
    with pytest.raises(oauth.ReauthRequired, match="invalid_grant"):
        tm.access_token()


# ---- normalize ---------------------------------------------------------------------------
def test_normalize():
    p = {"civilStartTime": {"date": {"year": 2026, "month": 12, "day": 1}},
         "steps": {"countSum": "10423"}}
    assert N.rollup_value("steps", p) == (date(2026, 12, 1), 10423.0)
    assert N.rollup_value("total-calories", p) == (date(2026, 12, 1), None)
    assert N.resting_hr({"dailyRestingHeartRate": {"date": {"year": 2026, "month": 1, "day": 2},
                                                  "beatsPerMinute": "52"}}) == (date(2026, 1, 2), 52.0)
    with pytest.raises(N.GoogleHealthParseError):
        N.civil_date({"date": {"year": 2026}})
    sl = [{"sleep": {"interval": {"civilEndTime": {"date": {"year": 2026, "month": 1, "day": 2}}},
                     "summary": {"minutesAsleep": "400"}, "metadata": {"nap": False}}},
          {"sleep": {"interval": {"civilEndTime": {"date": {"year": 2026, "month": 1, "day": 2}}},
                     "summary": {"minutesAsleep": "30"}, "metadata": {"nap": True}}},
          {"sleep": {"interval": {}}}]                                  # still processing
    assert N.sleep_by_day(sl) == {date(2026, 1, 2): 400.0}


def test_chunks():
    out = list(chunks(date(2026, 1, 1), date(2026, 1, 31), 14))
    assert out[0] == (date(2026, 1, 1), date(2026, 1, 15)) and out[-1][1] == date(2026, 1, 31)
    assert sum((b - a).days for a, b in out) == 30


# ---- sync --------------------------------------------------------------------------------
def seed(fake):
    for i in range(45):
        d = TODAY - timedelta(days=i)
        fake.rollups["steps"][d] = 8000 + i
        fake.rollups["total-calories"][d] = 3000 + i
        fake.rollups["active-energy-burned"][d] = 900
        fake.rhr[d] = 50 + i % 3
        fake.hrv[d] = 60.5
    fake.sleeps = [{"end": TODAY - timedelta(days=1), "mins": 420, "nap": False},
                   {"end": TODAY - timedelta(days=1), "mins": 25, "nap": True}]


def resolved(conn, metric):
    return {r["date"]: r["value"] for r in conn.execute(
        "SELECT date, value FROM daily_metric_resolved WHERE metric = ?", (metric,))}


def test_backfill_then_incremental(conn, tmp_path, client_file):
    fake = FakeGoogle()
    seed(fake)
    _, _, ad = make(tmp_path, client_file, fake)
    res = ad.sync(conn)
    assert res.errors == []
    steps = resolved(conn, "steps")
    assert len(steps) == 41 and steps[TODAY.isoformat()] == 8000        # 40 days + today
    assert resolved(conn, "kcal_out")["2026-12-01"] == 3007
    assert resolved(conn, "resting_hr")[TODAY.isoformat()] == 50
    assert resolved(conn, "sleep_min") == {"2026-12-07": 420.0}       # nap left out
    # total-calories never asked for more than 14 days, other rollups up to 90
    bodies = [json.loads(c.content) for c in fake.calls if c.url.path.endswith(":dailyRollUp")
              and "total-calories" in c.url.path]
    assert all((date(**b["range"]["end"]["date"]) - date(**b["range"]["start"]["date"])).days
               <= 14 for b in bodies)
    # a later value change inside the 7-day lookback replaces the old row
    fake.rollups["steps"][TODAY - timedelta(days=3)] = 1
    del fake.rollups["steps"][TODAY - timedelta(days=4)]
    fake.calls.clear()
    assert ad.sync(conn).errors == []
    steps = resolved(conn, "steps")
    assert steps[(TODAY - timedelta(days=3)).isoformat()] == 1
    assert (TODAY - timedelta(days=4)).isoformat() not in steps
    assert len(fake.calls) < 15                                        # only the window
    assert ACCESS not in str([c.url for c in fake.calls])


def test_401_refreshes_once(conn, tmp_path, client_file):
    fake = FakeGoogle()
    seed(fake)
    _, _, ad = make(tmp_path, client_file, fake)
    fake.reject_next_401 = 1
    assert ad.sync(conn).errors == [] and fake.refreshes == 1


def test_reauth_marks_all_streams(conn, tmp_path, client_file):
    fake = FakeGoogle()
    _, _, ad = make(tmp_path, client_file, fake,
                    refresh_expires_at=(NOW - timedelta(days=1)).isoformat())
    res = ad.sync(conn)
    assert len(res.errors) == 1 and "hd google auth" in res.errors[0]
    rows = conn.execute("SELECT source, last_error FROM sync_state").fetchall()
    assert {r["source"] for r in rows} == {"google:rollups", "google:daily", "google:sleep"}
    assert all("sign-in" in r["last_error"] for r in rows)
    assert not [c for c in fake.calls if c.url.host == "health.googleapis.com"]


def test_cli_loopback_sign_in(tmp_path, client_file, monkeypatch):
    import threading
    import time
    import urllib.error
    import urllib.request

    from healthdash.adapters.google_health import setup as gsetup
    from healthdash.config import Config, Paths

    cfg = Config(paths=Paths(data_dir=tmp_path))
    monkeypatch.setattr(gsetup, "client_info", lambda: oauth.load_client(client_file))
    seen = {}
    real_start = gsetup.PendingAuth.start

    def start(self, redirect_uri):
        url = real_start(self, redirect_uri)
        seen["redirect"], seen["url"] = redirect_uri, url
        return url
    monkeypatch.setattr(gsetup.PendingAuth, "start", start)
    monkeypatch.setattr(oauth, "exchange_code",
                        lambda c, code, redirect, verifier: {"refresh_token": "r" * 30,
                                                             "access_token": "a" * 30,
                                                             "code": code})

    def browser():
        while "url" not in seen:
            time.sleep(0.01)
        state = parse_qs(urlparse(seen["url"]).query)["state"][0]
        try:
            urllib.request.urlopen(f"{seen['redirect']}?code=abc&state={state}", timeout=5)
        except urllib.error.HTTPError:
            pass
    threading.Thread(target=browser, daemon=True).start()
    tok = gsetup.run_loopback_auth(cfg, open_browser=False, timeout=5)
    assert tok["code"] == "abc" and seen["redirect"].startswith("http://127.0.0.1:")
    assert gsetup.token_store(cfg).load()["refresh_token"] == "r" * 30


# ---- probe -------------------------------------------------------------------------------
def test_probe_reports_scopes_and_counts(tmp_path, client_file):
    from healthdash.adapters.google_health import probe

    fake = FakeGoogle()
    seed(fake)
    fake.hrv.clear()
    fake.rhr = {TODAY - timedelta(days=200): 55}          # only old data
    _, gc, _ = make(tmp_path, client_file, fake)
    out = {r["type"]: r for r in probe.run(gc, TODAY)}
    assert out["sleep"]["filtered"]["n"] == 2
    assert out["daily-resting-heart-rate"]["filtered"]["n"] == 0
    old = out["daily-resting-heart-rate"]["unfiltered"]
    assert old["n"] == 1 and old["newest"] == TODAY - timedelta(days=200)
    assert probe.describe(out["daily-heart-rate-variability"]["unfiltered"]) == "0 records"
    assert "to" in probe.describe(old) and "55" not in probe.describe(old)
    tok = {"scope": oauth.SCOPES[0] + " " + oauth.SCOPES[2]}
    assert [ok for _, ok in probe.scope_report(tok)] == [True, False, True]
    assert probe.scope_report({})[0][1] is None
    assert probe.scope_report(tok)[1][0] == "health_metrics_and_measurements"
