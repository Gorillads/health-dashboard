from datetime import date

import pytest
from fastapi.testclient import TestClient

from healthdash import settings
from healthdash.config import Config, Goals, Paths
from healthdash.metrics import dashboard
from healthdash.web.app import create_app


@pytest.fixture
def cfg():
    return Config(goals=Goals(weight_kg=0, strength_e1rm_kg={"Squat": 0}))


def test_no_overrides_means_file_values(conn, cfg):
    assert settings.effective(conn, cfg) == cfg


def test_saved_value_wins_and_reset_restores_file(conn, cfg):
    new = settings.save(conn, cfg, {"goals.weight_kg": 88.5, "goals.sessions_per_week": 5}, [])
    assert new.goals.weight_kg == 88.5 and new.goals.sessions_per_week == 5
    assert settings.effective(conn, cfg).goals.sessions_per_week == 5
    settings.save(conn, cfg, {}, ["goals.sessions_per_week"])
    eff = settings.effective(conn, cfg)
    assert eff.goals.sessions_per_week == 4 and eff.goals.weight_kg == 88.5


def test_value_equal_to_file_is_not_stored(conn, cfg):
    settings.save(conn, cfg, {"goals.sessions_per_week": 4, "goals.weight_kg": None,
                              "goals.strength_e1rm_kg": {"Squat": 0}}, [])
    assert settings.stored(conn) == {}


@pytest.mark.parametrize(("key", "value", "msg"), [
    ("goals.weight_kg", 5, "between"),
    ("goals.weight_kg", "80", "number"),
    ("goals.sessions_per_week", 3.5, "whole"),
    ("goals.weight_rate_pct", 3, "at most"),
    ("training.volume_band", [20, 10], "below"),
    ("tdee.primary_method", "magic", "choices"),
    ("profile.birth_date", "31-05-1990", "YYYY-MM-DD"),
    ("training.main_lifts", {"Squat": []}, "at least one"),
    ("training.main_lifts", {"Squat": ["A"], "squat": ["B"]}, "Two lifts"),
    ("paths.data_dir", "C:/", "cannot be edited"),
    ("timezone", "UTC", "cannot be edited"),
])
def test_bad_values_are_refused(conn, cfg, key, value, msg):
    with pytest.raises(settings.SettingsError, match=msg):
        settings.save(conn, cfg, {key: value}, [])
    assert settings.stored(conn) == {}


def test_strength_goal_needs_a_listed_lift(conn, cfg):
    with pytest.raises(settings.SettingsError, match="not listed: Row"):
        settings.save(conn, cfg, {"goals.strength_e1rm_kg": {"Row": 100}}, [])
    new = settings.save(conn, cfg, {
        "training.main_lifts": {"Squat": ["Squat (Barbell)"], "Row": ["Bent Over Row"]},
        "goals.strength_e1rm_kg": {"Squat": 180, "Row": 100}}, [])
    assert new.goals.strength_e1rm_kg == {"Squat": 180.0, "Row": 100.0}


def test_override_that_no_longer_fits_is_skipped(conn, cfg):
    conn.execute("INSERT INTO app_setting VALUES ('training.volume_band', '\"x\"', 'now')")
    conn.execute("INSERT INTO app_setting VALUES ('goals.sessions_per_week', '6', 'now')")
    conn.execute("INSERT INTO app_setting VALUES ('paths.data_dir', '\"/etc\"', 'now')")
    eff = settings.effective(conn, cfg)
    assert eff.training.volume_band == (10, 20) and eff.goals.sessions_per_week == 6
    assert eff.paths == cfg.paths


def test_weight_rate_setting_sets_band(cfg):
    plan = {"weekly_rate_pct": 0.25, "weight_goal": "gain"}
    assert dashboard.weight_band(plan, cfg)[1] == "MacrosFirst plan"
    cfg.goals.weight_rate_pct = -0.5
    band, src = dashboard.weight_band(plan, cfg)
    assert band == (-0.65, -0.35) and src == "your settings"


def test_settings_api(tmp_path):
    cfg = Config(paths=Paths(data_dir=tmp_path))
    c = TestClient(create_app(cfg, syncers=[], today=lambda: date(2026, 12, 8)),
                   base_url="http://127.0.0.1:8765")
    body = c.get("/api/settings").json()
    assert body["values"]["goals.sessions_per_week"] == 4 and body["overridden"] == []
    assert "chest" in body["options"]["muscles"]
    # no header: refused, nothing saved
    assert c.put("/api/settings", json={"set": {"goals.sessions_per_week": 6}}).status_code == 403
    h = {"X-Healthdash": "1"}
    r = c.put("/api/settings", json={"set": {"goals.sessions_per_week": 6}}, headers=h)
    assert r.status_code == 200 and r.json()["overridden"] == ["goals.sessions_per_week"]
    r = c.put("/api/settings", json={"set": {"goals.sessions_per_week": -1}}, headers=h)
    assert r.status_code == 400 and "between" in r.json()["detail"]
    r = c.put("/api/settings", json={"reset": ["goals.sessions_per_week"]}, headers=h)
    assert r.json()["values"]["goals.sessions_per_week"] == 4
    assert c.get("/api/dashboard").status_code == 200
