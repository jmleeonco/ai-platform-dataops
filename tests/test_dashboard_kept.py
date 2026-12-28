"""D-DASH-SPEED-2: on the live web `/` reads no run folder and asks the DB for nothing slow inside the request; what it
shows is renewed after a finished job; a slow page names its slow step in the log."""
import json
import time

import pytest
from conftest import DATASET
from fastapi.testclient import TestClient
from test_pipeline import make_run

from dataops import db as dbmod
from dataops.web import app as webapp
from dataops.web import steps


def _wait(cond, s=15):
    end = time.monotonic() + s
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


@pytest.fixture
def live(settings, mixed, test_db, monkeypatch):
    monkeypatch.setattr(webapp, "KEEP_POLL_S", 0.05)
    run = make_run(settings, mixed, DATASET)
    settings.db = test_db
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
    client = TestClient(webapp.create_app(settings, warm_views=True))
    assert run.id in client.get("/").text
    return settings, run, client


def test_a_busy_disk_or_db_does_not_hold_the_dashboard(live, monkeypatch):
    settings, run, client = live
    time.sleep(0.5)                                      # the refresh of the start has ended

    def slow(*a, **k):
        time.sleep(3)
        raise OSError("busy")
    for name in ("list_runs", "list_jobs", "central_history", "_backups"):
        monkeypatch.setattr(webapp, name, slow)
    monkeypatch.setattr(webapp.dbmod, "table_counts", slow)
    monkeypatch.setattr(webapp.dbmod, "migration_status", slow)
    t = time.monotonic()
    page = client.get("/")
    assert time.monotonic() - t < 1.5 and page.status_code == 200 and run.id in page.text and "기준" in page.text


def test_the_run_list_follows_a_job_without_a_request(live):
    settings, run, client = live
    settings.jobs_dir.mkdir(parents=True, exist_ok=True)
    job = settings.jobs_dir / "20261228T000000-abcdef-pilot.json"
    kept = settings.runs_dir.parent / "summaries" / "board.json"
    state = lambda: json.loads(kept.read_text())["value"]["runs"][0]["job"]      # noqa: E731
    job.write_text(json.dumps({"id": "x", "kind": "pilot", "run_id": run.id, "status": "running"}))
    _wait(lambda: state() == {"kind": "pilot", "status": "running"})
    assert "pilot running" in client.get("/").text
    job.write_text(json.dumps({"id": "x", "kind": "pilot", "run_id": run.id, "status": "done"}))
    _wait(lambda: state() is None)
    assert "pilot running" not in client.get("/").text


def test_the_log_names_the_slow_step(capfd):
    s = steps.Steps("/", 0.01)
    s.done("quick")
    time.sleep(0.03)
    s.done("disk")
    s.end()
    steps.Steps("/", 5).end()
    err = capfd.readouterr().err
    assert err.count("[slow]") == 1 and " / 0.0" in err and "disk 0.03" in err
