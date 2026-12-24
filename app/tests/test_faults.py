"""Fault switches and metrics, tested on the frontend app (needs no DB or Valkey)."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

APP = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(APP / "common"), str(APP / "frontend")]
import main  # noqa: E402  (the frontend)

client = TestClient(main.app)


def test_probes_and_metrics():
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert "http_requests_total" in client.get("/metrics").text


def test_home_shows_the_orders(monkeypatch):
    stats = {"by_status": {"done": 1234, "queued": 5}, "queue_depth": 2}
    answer = main.httpx.Response(200, json=stats, request=main.httpx.Request("GET", "http://api/"))
    monkeypatch.setattr(main.api, "get", lambda path: answer)
    assert "Orders: 1,234 done, 2 waiting" in client.get("/").text


def test_unknown_fault_is_rejected():
    assert client.post("/faults/nope").status_code == 404


def test_error_fault_toggles():
    client.post("/faults/errors?on=true")
    codes = {client.get("/does-not-matter").status_code for _ in range(40)}
    assert 500 in codes                      # roughly half fail
    assert client.get("/healthz").status_code == 200  # probes are never broken by faults
    client.post("/faults/errors?on=false")
    assert all(client.get("/healthz").status_code == 200 for _ in range(10))
    assert client.get("/faults").json()["errors"] is False


def test_crash_on_start(monkeypatch):
    monkeypatch.setenv("CRASH_ON_START", "true")
    import app_common
    with pytest.raises(SystemExit):
        app_common.create_app()


def test_faults_on_start(monkeypatch):
    monkeypatch.setenv("FAULTS_ON_START", "errors")
    import app_common
    assert app_common.create_app().state.faults["errors"] is True


def test_fault_switch_is_not_logged_as_a_warning(caplog):
    # The triage agent reads warnings: naming the fault there would hand the AI the answer.
    with caplog.at_level("INFO"):
        client.post("/faults/errors?on=true")
        client.post("/faults/errors?on=false")
    switched = [r for r in caplog.records if r.getMessage() == "fault switched"]
    assert len(switched) == 2 and all(r.levelname == "INFO" for r in switched)
