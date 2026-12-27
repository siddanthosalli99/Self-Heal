"""The engine's only contact with the outside world: Kubernetes, Prometheus, Valkey, Slack.

RBAC limits the ServiceAccount to get/patch Rollouts and delete pods (by label), in `demo` (charts/runbook-engine) and in
each namespace that opted in (a Role from Launchpad's chart). A service outside the demo is written "namespace/name".
"""
import json
import os
from datetime import datetime, timezone

import httpx
import protect
import redis
from kubernetes import client, config

PROM = os.getenv("PROMETHEUS_URL", "http://kube-prometheus-stack-prometheus.monitoring:9090")
SLACK = os.getenv("SLACK_WEBHOOK_URL", "")
TRIAGE = os.getenv("TRIAGE_URL", "")   # empty = no AI agent, rules.yaml only
ENROLMENTS = os.getenv("NAMESPACE", "")   # ConfigMaps for apps that Launchpad didn't create live beside the engine

config.load_incluster_config()
api = client.CustomObjectsApi()
core = client.CoreV1Api()
# Retries failed connections only (e.g. a DNS blip), where nothing was sent, so no message arrives twice.
slack = httpx.Client(transport=httpx.HTTPTransport(retries=3), timeout=5)


def _split(service):
    return service.split("/") if "/" in service else ("demo", service)


def _rollout(service):
    namespace, name = _split(service)
    return "argoproj.io", "v1alpha1", namespace, "rollouts", name


def _get(service):
    return api.get_namespaced_custom_object(*_rollout(service))


def _patch(service, body):
    api.patch_namespaced_custom_object(*_rollout(service), body)   # dict body = merge patch


def settings(service):
    """What the service allows, read fresh every time. None = not opted in. No permission to read it means the same."""
    namespace, name = _split(service)
    try:
        if ENROLMENTS:
            try:
                meta = core.read_namespaced_config_map(f"{namespace}.{name}", ENROLMENTS).metadata
                return protect.read(meta.labels, meta.annotations)
            except client.ApiException as exc:
                if exc.status != 404:
                    raise
        meta = _get(service)["metadata"]
    except client.ApiException as exc:
        if exc.status in (403, 404):
            return None
        raise
    return protect.read(meta.get("labels"), meta.get("annotations"))


def may_change(service):
    """Does Kubernetes let this engine change the service right now?"""
    namespace, name = _split(service)
    wish = client.V1ResourceAttributes(group="argoproj.io", resource="rollouts", verb="patch", namespace=namespace, name=name)
    review = client.V1SelfSubjectAccessReview(spec=client.V1SelfSubjectAccessReviewSpec(resource_attributes=wish))
    return client.AuthorizationV1Api().create_self_subject_access_review(review).status.allowed


def troubles(service):
    """Its alerts, also those that have only just begun (pending): [(alert, store)]."""
    namespace, name = _split(service)   # from settings and checked labels only, see Engine.handle_outside
    # the demo's alerts have no namespace label, see alert_firing
    which = f'alertname=~"Service.+", namespace="{namespace}"' if "/" in service else 'alertname=~"Demo.+"'
    q = f'ALERTS{{{which}, service="{name}"}}'
    r = httpx.get(f"{PROM}/api/v1/query", params={"query": q}, timeout=10)
    r.raise_for_status()
    return sorted({(x["metric"]["alertname"], x["metric"].get("store")) for x in r.json()["data"]["result"]}, key=str)


def restart(service):
    if _get(service).get("status", {}).get("availableReplicas", 0) == 0:
        # Nothing is serving, so there is no availability to protect: delete the pods and let the
        # ReplicaSet recreate them. (The controller's restart below refuses when 0 pods are available.)
        namespace, name = _split(service)
        core.delete_collection_namespaced_pod(namespace, label_selector=f"app={name}")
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
    api.patch_namespaced_custom_object_status(*_rollout(service), {"status": {"abort": True}})


def requeue_stuck(service):
    valkey, n = redis.Redis(host=f"valkey.{_split(service)[0]}", socket_timeout=5), 0
    while valkey.lmove("processing", "jobs", "RIGHT", "RIGHT"):   # oldest stuck job goes next in line
        n += 1
    return n


def alert_firing(alert, service):
    # Callers pass allowlisted names only (Engine.check), so this string is safe to build.
    namespace, name = _split(service)
    where = f', namespace="{namespace}"' if "/" in service else ""   # the demo's alerts have no such label
    q = f'ALERTS{{alertstate="firing", alertname="{alert}", service="{name}"{where}}}'
    r = httpx.get(f"{PROM}/api/v1/query", params={"query": q}, timeout=10)
    r.raise_for_status()
    return len(r.json()["data"]["result"]) > 0


def notify(text):
    if not SLACK:
        print(json.dumps({"event": "notify", "text": text}), flush=True)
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
