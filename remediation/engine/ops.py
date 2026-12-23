"""The engine's only contact with the outside world: Kubernetes, Prometheus, Valkey, Slack.

RBAC (charts/runbook-engine) limits the ServiceAccount to get/patch Rollouts and delete pods (by label) in namespace demo.
"""
import json
import os
from datetime import datetime, timezone

import httpx
import redis
from kubernetes import client, config

NS = "demo"
PROM = os.getenv("PROMETHEUS_URL", "http://kube-prometheus-stack-prometheus.monitoring:9090")
SLACK = os.getenv("SLACK_WEBHOOK_URL", "")
TRIAGE = os.getenv("TRIAGE_URL", "")   # empty = no AI agent, rules.yaml only
ROLLOUT = ("argoproj.io", "v1alpha1", NS, "rollouts")

config.load_incluster_config()
api = client.CustomObjectsApi()
core = client.CoreV1Api()
valkey = redis.Redis(host=os.getenv("VALKEY_HOST", "valkey.demo"), socket_timeout=5)
# Retries failed connections only (e.g. a DNS blip), where nothing was sent, so no message arrives twice.
slack = httpx.Client(transport=httpx.HTTPTransport(retries=3), timeout=5)


def _get(name):
    return api.get_namespaced_custom_object(*ROLLOUT, name)


def _patch(name, body):
    api.patch_namespaced_custom_object(*ROLLOUT, name, body)   # dict body = merge patch


def restart(service):
    if _get(service).get("status", {}).get("availableReplicas", 0) == 0:
        # Nothing is serving, so there is no availability to protect: delete the pods and let the
        # ReplicaSet recreate them. (The controller's restart below refuses when 0 pods are available.)
        core.delete_collection_namespaced_pod(NS, label_selector=f"app={service}")
        return
    # Same as `kubectl argo rollouts restart`: the controller replaces pods one at a time.
    _patch(service, {"spec": {"restartAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}})


def replicas(service):
    return _get(service)["spec"]["replicas"]


def scale(service, n):
    _patch(service, {"spec": {"replicas": n}})


def rollout_in_progress(service):
    s = _get(service).get("status", {})
    return bool(s.get("stableRS")) and s.get("currentPodHash") != s["stableRS"]


def abort_rollout(service):
    # Same as `kubectl argo rollouts abort`: status.abort, so Argo CD (which owns spec) doesn't undo it.
    api.patch_namespaced_custom_object_status(*ROLLOUT, service, {"status": {"abort": True}})


def requeue_stuck():
    n = 0
    while valkey.lmove("processing", "jobs", "RIGHT", "RIGHT"):   # oldest stuck job goes next in line
        n += 1
    return n


def alert_firing(alert, service):
    # Callers pass allowlisted names only (Engine.check), so this string is safe to build.
    q = f'ALERTS{{alertstate="firing", alertname="{alert}", service="{service}"}}'
    r = httpx.get(f"{PROM}/api/v1/query", params={"query": q}, timeout=10)
    r.raise_for_status()
    return len(r.json()["data"]["result"]) > 0


def notify(text):
    if not SLACK:
        print(f'{{"event": "notify", "text": {text!r}}}', flush=True)
        return
    try:
        slack.post(SLACK, json={"text": text}).raise_for_status()
    except httpx.HTTPError as exc:   # Slack down must never stop a fix
        # Never print exc itself: it can contain the webhook URL, which is a secret.
        status = getattr(getattr(exc, "response", None), "status_code", "no answer")
        print(json.dumps({"event": "notify_failed", "error": type(exc).__name__, "status": status}), flush=True)


def triage(request):
    if not TRIAGE:
        return None
    # The agent gathers evidence and calls a model: allow it a while, but never block a fix for long.
    r = httpx.post(f"{TRIAGE}/triage", json=request, timeout=60)
    r.raise_for_status()
    return r.json()
