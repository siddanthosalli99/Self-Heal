"""ops.py talks to real services; only the parts that must never leak or crash are tested here."""
import json
import socket
import sys
from pathlib import Path

import httpx
import kubernetes

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_slack_errors_never_log_the_webhook_address(monkeypatch, capsys):
    # httpx puts the full URL in its error text, and the webhook URL is a secret.
    monkeypatch.setattr(kubernetes.config, "load_incluster_config", lambda: None)
    import ops
    url = "https://hooks.example/services/SECRET"
    monkeypatch.setattr(ops, "SLACK", url)
    monkeypatch.setattr(ops.slack, "post", lambda *a, **k: httpx.Response(404, request=httpx.Request("POST", url)))
    ops.notify("hello")
    out = capsys.readouterr().out
    assert "notify_failed" in out and "404" in out and "SECRET" not in out


def test_slack_message_survives_a_dns_blip(monkeypatch, capsys):
    # Regression (live test 2026-12-22): one failed DNS lookup lost an approval link for good.
    monkeypatch.setattr(kubernetes.config, "load_incluster_config", lambda: None)
    import ops
    lookups = []
    def no_dns(*a, **k):
        lookups.append(1)
        raise socket.gaierror(-5, "No address associated with hostname")
    monkeypatch.setattr(ops, "SLACK", "http://hooks.example/services/SECRET")
    monkeypatch.setattr(socket, "create_connection", no_dns)
    ops.notify("hello")
    out = capsys.readouterr().out
    assert len(lookups) == 4 and "notify_failed" in out and "SECRET" not in out


def test_troubles_asks_for_the_right_alerts(monkeypatch):
    # The demo's alerts are called Demo... and have no namespace label; a wrong query would silently find no cause.
    monkeypatch.setattr(kubernetes.config, "load_incluster_config", lambda: None)
    import ops
    asked = []
    def answer(url, params, timeout):
        asked.append(params["query"])
        return httpx.Response(200, json={"data": {"result": []}}, request=httpx.Request("GET", url))
    monkeypatch.setattr(ops.httpx, "get", answer)
    ops.troubles("api")
    ops.troubles("svc-orders/orders")
    assert asked == ['ALERTS{alertname=~"Demo.+", service="api"}',
                     'ALERTS{alertname=~"Service.+", namespace="svc-orders", service="orders"}']


def test_without_slack_the_message_is_logged_as_json(monkeypatch, capsys):
    monkeypatch.setattr(kubernetes.config, "load_incluster_config", lambda: None)
    import ops
    monkeypatch.setattr(ops, "SLACK", "")
    ops.notify("it's \"broken\"")
    assert json.loads(capsys.readouterr().out) == {"event": "notify", "text": "it's \"broken\""}
