from datetime import date

from test_metrics_dashboard import TODAY, seed

from healthdash import selfcheck
from healthdash.config import Config


def test_all_checks_pass_on_seeded_and_empty_db(conn):
    assert all(r["ok"] for r in selfcheck.checks(conn, Config(), TODAY))   # empty
    seed(conn)
    res = selfcheck.checks(conn, Config(), TODAY)
    assert [r for r in res if not r["ok"]] == [] and len(res) > 30


def test_failure_is_reported_not_raised():
    r = selfcheck._run("boom", lambda: 1 / 0)
    assert not r["ok"] and r["error"].startswith("ZeroDivisionError at test_selfcheck.py")


def test_coverage_and_notes(conn):
    seed(conn)
    cov = selfcheck.coverage(conn, TODAY)
    assert cov["metrics"]["weight_kg"]["source"] == "macrosfirst"    # resolved source only
    assert cov["workouts"]["total"] == 6
    notes = selfcheck.notes(conn, Config(), TODAY)
    assert any("Bench press" in n for n in notes)    # main lift with no matching exercise


def test_google_notes_explain_empty_data(conn, monkeypatch, tmp_path):
    from healthdash.adapters.google_health import setup as gsetup
    from healthdash.config import Paths
    cfg = Config(paths=Paths(data_dir=tmp_path))
    monkeypatch.setattr(gsetup, "configured", lambda: False)
    assert "not set up" in selfcheck.google_notes(conn, cfg)[0]
    monkeypatch.setattr(gsetup, "configured", lambda: True)
    assert "not signed in" in selfcheck.google_notes(conn, cfg)[0]
    gsetup.token_store(cfg).path.write_text("{}")
    assert "never synced" in selfcheck.google_notes(conn, cfg)[0]
    conn.execute("INSERT INTO sync_state (source, last_error) VALUES ('google_health:steps', 'x')")
    assert "failed" in selfcheck.google_notes(conn, cfg)[0]
    conn.execute("INSERT INTO daily_metric VALUES ('2026-12-01', 'steps', 'google_health', 5, 'x')")
    assert selfcheck.google_notes(conn, cfg) == []


def test_note_for_days_before_first_target(conn):
    rows = [(f"2026-01-0{d}", "kcal_in", "macrosfirst", 2500) for d in range(1, 6)]
    rows += [(f"2026-01-0{d}", "kcal_target", "macrosfirst", 2600) for d in range(4, 6)]
    conn.executemany("INSERT INTO daily_metric VALUES (?, ?, ?, ?, 'x')", rows)
    notes = selfcheck.notes(conn, Config(), date(2026, 1, 6))
    assert any(n.startswith("3 logged days before 2026-01-04") for n in notes)
