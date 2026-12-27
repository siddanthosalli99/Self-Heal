"""The public page: what a stranger may break, when, and what they never see."""
import importlib.util
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "common"))
spec = importlib.util.spec_from_file_location("public_main", APP / "public" / "main.py")
public = importlib.util.module_from_spec(spec)
spec.loader.exec_module(public)
client = TestClient(public.app)   # without `with`: the thread that looks at the cluster never starts


def incident(service="api", state="healed", ago=0, *more):
    then = time.time() - ago
    events = [{"ts": then, "event": "alert_received"}, {"ts": then, "event": "action_started", "runbook": "restart-service"}]
    return {"id": "x", "started": then, "alert": "DemoHighLatency", "service": service, "state": state,
            "events": events + [*more]}


@pytest.fixture(autouse=True)
def cluster(monkeypatch):
    """The three services and the engine, faked."""
    on, seen = {"frontend": {}, "api": {}, "worker": {}}, []

    def answer(request):
        host, path = request.url.host, request.url.path
        if path == "/api/incidents":
            return httpx.Response(200, json=cluster.incidents)
        if path == "/orders/stats":
            return httpx.Response(200, json={"queue_depth": 3})
        if request.method == "POST":
            on[host][path.split("/")[-1]] = request.url.params["on"] == "true"
            seen.append(f"{host}{path}={request.url.params['on']}")
        return httpx.Response(200, json=on[host])

    cluster.incidents, cluster.on, cluster.seen = [], on, seen
    monkeypatch.setattr(public, "web", httpx.Client(transport=httpx.MockTransport(answer)))
    public.news.update(at=time.time(), faults=[], queue=None, incidents=[])
    public.on_since.clear()
    public.last_break.clear()
    return cluster


def test_one_fault_at_a_time(cluster):
    assert client.get("/api/state").json()["last_break"] is None
    assert client.post("/api/break/api-slow").status_code == 200
    assert client.post("/api/break/worker-stuck").status_code == 409
    assert cluster.seen == ["api/faults/latency=true"]
    public.look()
    assert client.get("/api/state").json()["broken"] == ["api: latency"]
    assert client.post("/api/break/api-slow").status_code == 409


def test_only_faults_from_the_list(cluster):
    assert client.post("/api/break/memory_leak").status_code == 404
    for path in ("/faults", "/metrics", "/docs", "/openapi.json", "/api/incidents"):
        assert client.get(path).status_code == 404
    assert client.post("/faults/errors").status_code == 404 and cluster.seen == []


@pytest.mark.parametrize("incidents, fault, allowed", [
    ([], "api-slow", True),
    ([incident(ago=300)], "api-slow", False),                       # the engine's own cooldown would block the repair
    ([incident("postgres", ago=300)], "api-errors", False),         # that one restarted the api
    ([incident(ago=300)], "worker-stuck", True),
    ([incident(ago=700)], "api-slow", True),
    ([incident("worker", "repairing", 60)], "api-slow", False),     # still busy
    ([incident("worker", "asking", 1300)], "api-slow", True),       # an old one doesn't block the demo for good
    ([incident(ago=1000 + n) for n in range(5)], "worker-stuck", False),   # the engine's hourly limit
])
def test_only_what_the_engine_can_repair(incidents, fault, allowed):
    public.news["incidents"] = incidents
    assert client.post(f"/api/break/{fault}").status_code == (200 if allowed else 409)


def test_nothing_breaks_without_the_healer(cluster):
    public.news["at"] = time.time() - 61
    assert client.post("/api/break/api-slow").status_code == 409 and cluster.seen == []


def test_a_forgotten_fault_is_switched_off(cluster):
    client.post("/api/break/api-slow")
    public.look()
    assert cluster.on["api"]["latency"] is True
    public.on_since["api", "latency"] -= public.GIVE_UP + 1
    public.look()
    assert cluster.on["api"]["latency"] is False


def test_what_a_visitor_never_sees(cluster):
    cluster.incidents = [
        incident("api", "asking", 5,
                 {"ts": 1, "event": "approval_requested", "runbook": "scale-up", "approval": "SECRET-ID"},
                 {"ts": 2, "event": "action_failed", "error": "SECRET-ERROR"},
                 {"ts": 3, "event": "triage", "provider": "groq", "root_cause": "see https://evil.example/x now"},
                 {"ts": 4, "event": "something new", "detail": "SECRET-NEW"}),
        incident("svc-orders/orders")]
    public.look()
    text = client.get("/api/state").text
    assert "SECRET" not in text and "svc-orders" not in text and "evil.example" not in text
    assert "The AI suggests scale-up" in text and "see [link removed] now" in text
