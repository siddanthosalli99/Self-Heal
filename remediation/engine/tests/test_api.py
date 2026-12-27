"""The API for the website: who may ask, what it tells, and what it never tells."""

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).parent)]
import api  # noqa: E402
from test_outside import EMAILS, ORDERS, Cluster, fire, wait, world  # noqa: E402, F401

SIGNED = {"Authorization": "Bearer test"}


@pytest.fixture
def site(world, monkeypatch):  # noqa: F811
    monkeypatch.setenv("API_TOKEN", "test")
    world.may_change = lambda service: world.meta[service][1]["selfheal.launchpad/level"] != "watch"
    world.eng = world.engine()
    app = FastAPI()
    app.include_router(api.router(world.eng))
    world.client = TestClient(app)
    return world


@pytest.mark.parametrize(
    "method, path", [("GET", "/api/incidents"), ("GET", "/api/protection/svc-orders/orders"), ("POST", "/api/approvals/x")]
)
def test_nothing_without_the_token(site, monkeypatch, method, path):
    body = {"approve": True, "by": "me"}
    assert site.client.request(method, path, json=body).status_code == 401
    assert site.client.request(method, path, json=body, headers={"Authorization": "Bearer wrong"}).status_code == 401
    monkeypatch.delenv("API_TOKEN")  # no token set up: the API doesn't exist, and "Bearer " opens nothing
    assert site.client.request(method, path, json=body, headers={"Authorization": "Bearer "}).status_code == 404


def test_the_read_token_only_reads_incidents(site, monkeypatch):
    monkeypatch.setenv("READ_TOKEN", "reader")
    reader = {"Authorization": "Bearer reader"}
    for api_token, refused in (("test", 401), ("", 404)):  # with and without the website's own token
        monkeypatch.setenv("API_TOKEN", api_token)
        assert site.client.get("/api/incidents", headers=reader).status_code == 200
        assert site.client.get("/api/protection/svc-orders/orders", headers=reader).status_code == refused
        assert site.client.post("/api/approvals/x", json={"approve": True, "by": "me"}, headers=reader).status_code == refused


def test_a_repair_as_a_story(site):
    fire(site, site.eng, ORDERS)
    (story,) = site.client.get("/api/incidents", headers=SIGNED).json()
    assert (story["service"], story["alert"], story["state"]) == (ORDERS, "ServiceHighErrorRate", "healed")
    assert [e["event"] for e in story["events"]] == ["alert_received", "action_started", "action_done", "verified"]
    assert site.client.get(f"/api/incidents?service={EMAILS}", headers=SIGNED).json() == []


def test_only_real_incidents_are_stories(site):
    site.eng.handle_alert(
        {"status": "resolved", "labels": {"alertname": "ServiceDown", "service": "orders", "namespace": "svc-orders"}}
    )
    del site.meta[EMAILS]
    fire(site, site.eng, EMAILS)
    assert site.client.get("/api/incidents", headers=SIGNED).json() == []


def test_an_answer_from_the_website(site):
    site.meta[ORDERS] = Cluster.enrol("ask")
    fire(site, site.eng, ORDERS)
    (story,) = site.client.get("/api/incidents", headers=SIGNED).json()
    assert story["state"] == "asking" and "token" not in str(story).lower()
    path = f"/api/approvals/{story['approval']['id']}"
    assert site.client.post(path, json={"approve": True, "by": ""}, headers=SIGNED).status_code == 422
    assert site.client.post(path, json={"approve": True, "by": "riya"}, headers=SIGNED).json() == {"result": "approved"}
    assert site.client.post(path, json={"approve": True, "by": "riya"}, headers=SIGNED).status_code == 404  # only once
    wait(lambda: site.calls == [("restart", ORDERS)])
    wait(lambda: site.client.get("/api/incidents", headers=SIGNED).json()[0]["state"] == "healed")
    (story,) = site.client.get("/api/incidents", headers=SIGNED).json()
    assert story["approval"] is None and "riya" in str(story["events"])


def test_protection_is_what_the_engine_itself_sees(site):
    ask = lambda service: site.client.get(f"/api/protection/{service}", headers=SIGNED)  # noqa: E731
    assert ask(ORDERS).json() | {"level": "auto", "may_change": True} == ask(ORDERS).json()
    site.meta[ORDERS] = Cluster.enrol("watch")
    assert ask(ORDERS).json()["may_change"] is False
    site.may_change = lambda service: 1 / 0
    assert ask(ORDERS).json()["may_change"] is None
    assert ask("svc-x/x").json() == {"opted_in": False} and ask("svc-x/X..").status_code == 422


def test_an_alert_that_ends_by_itself_is_over(site):
    site.meta[ORDERS] = Cluster.enrol("watch")
    fire(site, site.eng, ORDERS)
    labels = {"alertname": "ServiceHighErrorRate", "service": "orders", "namespace": "svc-orders"}
    assert site.client.get("/api/incidents", headers=SIGNED).json()[0]["state"] == "needs_human"
    site.eng.handle_alert({"status": "resolved", "labels": labels})
    (story,) = site.client.get("/api/incidents", headers=SIGNED).json()
    assert story["state"] == "over" and story["events"][-1]["event"] == "alert_ended"


def test_a_repair_stays_healed_when_its_alert_ends(site):
    fire(site, site.eng, ORDERS)
    labels = {"alertname": "ServiceHighErrorRate", "service": "orders", "namespace": "svc-orders"}
    site.eng.handle_alert({"status": "resolved", "labels": labels})
    (story,) = site.client.get("/api/incidents", headers=SIGNED).json()
    assert story["state"] == "healed"
