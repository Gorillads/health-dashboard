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
