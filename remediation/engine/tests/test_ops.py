"""ops.py talks to real services; only the parts that must never leak or crash are tested here."""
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
    monkeypatch.setattr(ops.httpx, "post", lambda *a, **k: httpx.Response(404, request=httpx.Request("POST", url)))
    ops.notify("hello")
    out = capsys.readouterr().out
    assert "notify_failed" in out and "404" in out and "SECRET" not in out
