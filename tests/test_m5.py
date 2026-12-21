"""M5: backups, scheduler, autostart shortcut and the server's status/shutdown endpoints."""

import sqlite3
import subprocess
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from healthdash import autostart, backup
from healthdash.adapters.base import SyncResult
from healthdash.config import Config, Paths, Schedule, load_config
from healthdash.db import connect, migrate
from healthdash.scheduler import FIRST_SYNC_DELAY, Scheduler
from healthdash.web.app import create_app

T0 = datetime(2026, 12, 21, 1, 0, tzinfo=UTC)     # 02:00 in Copenhagen


@pytest.fixture
def cfg(tmp_path):
    c = Config(paths=Paths(data_dir=tmp_path / "data"))
    conn = connect(c.paths.db_path)
    migrate(conn)
    conn.execute("INSERT INTO app_setting VALUES ('x', '1', 'now')")
    conn.close()
    return c


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


# ---- backup ------------------------------------------------------------------------------
def test_backup_is_a_complete_single_file_and_prunes(cfg, tmp_path):
    folder = cfg.paths.backups
    assert folder == cfg.paths.data_dir / "backups"
    for i in range(5):
        backup.make(cfg.paths.db_path, folder, datetime(2026, 12, 1 + i, 3, 5), keep=3)
    files = backup.backups(folder)
    assert [f.name for f in files] == [f"healthdash-2026-12-0{d}-0305.sqlite" for d in (3, 4, 5)]
    assert not list(folder.glob("*.partial")) and not list(folder.glob("*-wal"))
    c = sqlite3.connect(files[-1])
    assert c.execute("SELECT value FROM app_setting WHERE key='x'").fetchone()[0] == "1"
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    c.close()
    assert backup.backup_date(files[-1]) == date(2026, 12, 5)
    (folder / "notes.txt").write_text("not a backup")
    assert len(backup.backups(folder)) == 3


def test_backup_keep_zero_keeps_all_and_missing_db_errors(cfg, tmp_path):
    for i in range(3):
        backup.make(cfg.paths.db_path, tmp_path / "b", datetime(2026, 1, 1 + i), keep=0)
    assert len(backup.backups(tmp_path / "b")) == 3
    with pytest.raises(backup.BackupError):
        backup.make(tmp_path / "nope.sqlite", tmp_path / "b", datetime(2026, 1, 9), keep=0)


def test_backup_dir_setting(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[paths]\nbackup_dir = ""\n[schedule]\nsync_every_minutes = 0\n')
    c = load_config(p)
    assert c.paths.backups == Path("data") / "backups" and c.schedule.sync_every_minutes == 0
    p.write_text('[paths]\nbackup_dir = "D:/OneDrive/hd"\n')
    assert load_config(p).paths.backups == Path("D:/OneDrive/hd")
    with pytest.raises(ValueError):
        Schedule(backup_hour=24)


# ---- scheduler -----------------------------------------------------------------------------
def test_sync_runs_after_delay_then_every_interval(cfg):
    clock, calls = Clock(T0), []
    s = Scheduler(cfg, lambda trig: calls.append(trig) or [{"source": "Hevy", "ok": True,
                                                            "errors": []}], now=clock)
    cfg.schedule.backup_keep = 0
    s.tick()
    assert calls == []
    clock.t += FIRST_SYNC_DELAY
    s.tick()
    assert calls == ["schedule"] and s.last_sync["ok"]
    clock.t += timedelta(minutes=59)
    s.tick()
    assert len(calls) == 1
    clock.t += timedelta(hours=5)             # PC slept: one catch-up sync, not five
    s.tick()
    s.tick()
    assert len(calls) == 2


def test_sync_busy_errors_and_crash_are_handled(cfg):
    clock = Clock(T0 + FIRST_SYNC_DELAY)
    cfg.schedule.backup_keep = 0
    results = iter([None, [{"source": "Google Health", "ok": False, "errors": ["expired"]}]])

    def run(_):
        r = next(results, "boom")
        if r == "boom":
            raise RuntimeError("network down")
        return r

    s = Scheduler(cfg, run, now=clock)
    s.next_sync = clock.t
    s.tick()                                    # busy: retry in 5 minutes
    assert s.last_sync is None and s.next_sync == clock.t + timedelta(minutes=5)
    clock.t = s.next_sync
    s.tick()
    assert s.last_sync["errors"] == ["Google Health: expired"]
    clock.t = s.next_sync
    s.tick()                                    # an exception does not kill the loop
    assert s.last_sync["errors"] == ["all: network down"]


def test_sync_off(cfg):
    cfg.schedule.sync_every_minutes = 0
    s = Scheduler(cfg, lambda _: pytest.fail("should not sync"), now=Clock(T0 + timedelta(days=1)))
    s.tick()
    assert s.state()["next_sync_at"] is None


def test_backup_once_per_day_after_hour_and_catch_up(cfg):
    cfg.schedule.sync_every_minutes = 0
    clock = Clock(T0)                           # 02:00 local, no backups yet: catch up now
    s = Scheduler(cfg, lambda _: [], now=clock)
    s.tick()
    assert [f.name for f in backup.backups(cfg.paths.backups)] == ["healthdash-2026-12-21-0200.sqlite"]
    clock.t += timedelta(hours=3)               # same day: nothing
    s.tick()
    assert len(backup.backups(cfg.paths.backups)) == 1
    clock.t = datetime(2026, 12, 22, 1, 30, tzinfo=UTC)   # 02:30 next day: before 03:00
    s.tick()
    assert len(backup.backups(cfg.paths.backups)) == 1
    clock.t = datetime(2026, 12, 22, 2, 1, tzinfo=UTC)    # 03:01
    s.tick()
    assert backup.latest(cfg.paths.backups).name == "healthdash-2026-12-22-0301.sqlite"
    clock.t = datetime(2026, 12, 25, 0, 30, tzinfo=UTC)   # PC off 2 nights, on at 01:30
    s.tick()
    assert backup.latest(cfg.paths.backups).name == "healthdash-2026-12-25-0130.sqlite"
    st = s.state()
    assert st["backup_count"] == 3 and st["last_backup"].endswith("0130.sqlite")


def test_backup_failure_is_reported(cfg, tmp_path):
    cfg.schedule.sync_every_minutes = 0
    cfg.paths.data_dir = tmp_path / "empty"       # no database here
    s = Scheduler(cfg, lambda _: [], now=Clock(T0))
    s.tick()
    assert "no database" in s.state()["last_backup_error"]


# ---- web -----------------------------------------------------------------------------------
def test_status_shutdown_and_schedule_state(cfg):
    stopped = []
    app = create_app(cfg, syncers=[], today=lambda: date(2026, 12, 21),
                     stop=lambda: stopped.append(1))
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    st = c.get("/api/status").json()
    assert st["app"] == "healthdash" and st["schedule"]["running"] is False
    assert c.get("/api/dashboard").json()["schedule"]["backup_keep"] == 30
    assert c.post("/api/shutdown").status_code == 403 and not stopped
    assert c.post("/api/shutdown", headers={"X-Healthdash": "1"}).json() == {"stopping": True}
    assert stopped == [1]
    no_stop = TestClient(create_app(cfg, syncers=[]), base_url="http://127.0.0.1:8765")
    assert no_stop.post("/api/shutdown", headers={"X-Healthdash": "1"}).status_code == 409


def test_scheduler_runs_inside_app_and_shares_the_sync_lock(cfg, monkeypatch):
    import healthdash.scheduler as S
    monkeypatch.setattr(S, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(S, "FIRST_SYNC_DELAY", timedelta(0))
    ran = []

    def src(conn):
        ran.append(1)
        return SyncResult("x")

    app = create_app(cfg, syncers=[("Hevy", src)], schedule=True)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        import time
        for _ in range(500):                    # sync, then backup, in the same tick
            sc = c.get("/api/status").json()["schedule"]
            if sc["last_sync"] and (sc["last_backup"] or sc["last_backup_error"]):
                break
            time.sleep(0.01)
        assert sc["running"] and sc["last_sync"]["ok"]
        assert sc["last_backup"] and sc["last_backup_error"] is None
    assert len(ran) == 1


# ---- autostart -------------------------------------------------------------------------------
def test_autostart_shortcut(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData" / "Roaming"))
    project = tmp_path / "health dashboard"
    project.mkdir()
    (project / "pyproject.toml").write_text("")
    seen = {}

    def fake_run(cmd, env, **kw):
        seen.update(cmd=cmd, env=env)
        Path(env["HD_LNK"]).parent.mkdir(parents=True, exist_ok=True)
        Path(env["HD_LNK"]).write_text("lnk")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    link = autostart.install(project, run=fake_run)
    assert link.name == "healthdash.lnk" and "Startup" in str(link)
    assert seen["cmd"][0] == "powershell" and "$env:HD_LNK" in seen["cmd"][-1]
    assert str(project) not in seen["cmd"][-1]          # paths only via env vars
    assert seen["env"]["HD_DIR"] == str(project)
    assert seen["env"]["HD_ARGS"] == "-m healthdash serve --background"
    assert autostart.remove() is True and autostart.remove() is False
    with pytest.raises(autostart.AutostartError):
        autostart.install(tmp_path, run=fake_run)          # not the project folder


def test_autostart_failure_and_other_os(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "pyproject.toml").write_text("")
    monkeypatch.setattr(autostart.sys, "platform", "linux")
    with pytest.raises(autostart.AutostartError, match="Windows"):
        autostart.install(tmp_path)
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    with pytest.raises(autostart.AutostartError, match="denied"):
        autostart.install(tmp_path, run=lambda cmd, **kw: subprocess.CompletedProcess(
            cmd, 1, "", "Access denied"))


def test_start_background_is_detached(tmp_path):
    seen = {}
    autostart.start_background(tmp_path, popen=lambda cmd, **kw: seen.update(cmd=cmd, kw=kw))
    assert seen["cmd"][1:] == ["-m", "healthdash", "serve", "--background"]
    assert seen["kw"]["cwd"] == str(tmp_path) and seen["kw"]["stdout"] == subprocess.DEVNULL
