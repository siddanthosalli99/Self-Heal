"""Read-only investigation tools. Everything here only GETs: Prometheus, Loki, the Kubernetes API, GitHub.

RBAC (charts/triage-agent) gives the ServiceAccount get/list on pods, pods/log, events and rollouts
in `demo`, nothing that writes. The output is one compact text block: it is sent to an LLM with
daily token limits, so numbers are rounded and repeated log lines are counted, not repeated.
"""
import json
import os
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import httpx

NS = "demo"
PROM = os.getenv("PROMETHEUS_URL", "http://kube-prometheus-stack-prometheus.monitoring:9090")
LOKI = os.getenv("LOKI_URL", "http://loki.logging:3100")
REPO = os.getenv("GITHUB_REPO", "siddanthosalli99/Self-Heal")
APP_PATHS = 'path!~"/healthz|/readyz|/metrics|/faults.*"'

# name -> PromQL. Fixed queries over all demo services, so an upstream cause (api slow -> frontend slow) shows up.
QUERIES = {
    "firing_alerts": 'ALERTS{alertstate="firing", alertname=~"Demo.*"}',
    "req_per_s": f'sum by (service) (rate(http_requests_total{{namespace="{NS}", {APP_PATHS}}}[2m]))',
    # "or 0 * total": a healthy service shows 0 instead of no line at all (missing data reads as "unknown")
    "error_ratio": f'(sum by (service) (rate(http_requests_total{{namespace="{NS}", status=~"5..", {APP_PATHS}}}[2m]))'
                   f' or 0 * sum by (service) (rate(http_requests_total{{namespace="{NS}", {APP_PATHS}}}[2m])))'
                   f' / sum by (service) (rate(http_requests_total{{namespace="{NS}", {APP_PATHS}}}[2m]))',
    "p95_seconds": f'histogram_quantile(0.95, sum by (service, le) (rate(http_request_duration_seconds_bucket'
                   f'{{namespace="{NS}", {APP_PATHS}}}[2m])))',
    "restarts_15m": f'sum by (container) (increase(kube_pod_container_status_restarts_total{{namespace="{NS}"}}[15m]))',
    "memory_vs_limit": f'max by (container) (container_memory_working_set_bytes{{namespace="{NS}", container!=""}}'
                       f' / on (namespace, pod, container) kube_pod_container_resource_limits{{resource="memory"}})',
    "queue_depth": f'worker_queue_depth{{namespace="{NS}"}}',
    "db_connections_used": f'sum(pg_stat_activity_count{{namespace="{NS}"}})'
                           f' / max(pg_settings_max_connections{{namespace="{NS}"}})',
}


def _get(url, **params):
    r = httpx.get(url, params=params, timeout=httpx.Timeout(10, connect=3))
    r.raise_for_status()
    return r.json()


def metrics():
    out = []
    for name, q in QUERIES.items():
        for s in _get(f"{PROM}/api/v1/query", query=q)["data"]["result"]:
            labels = {k: v for k, v in s["metric"].items() if k in ("alertname", "service", "container", "queue")}
            tag = ",".join(f"{k}={v}" for k, v in sorted(labels.items()))
            value = float(s["value"][1])
            if name == "restarts_15m" and value == 0:
                continue                  # only containers that did restart are news
            out.append(f"{name}{{{tag}}} = {value:.3g}")
    return out or ["(no data)"]


def logs(service, minutes=5, limit=200, top=12):
    """Warnings/errors, failed and slow requests from Loki, repeated lines collapsed into counts."""
    q = f'{{namespace="{NS}", app="{service}"}}'
    end = time.time_ns()
    data = _get(f"{LOKI}/loki/api/v1/query_range", query=q, limit=limit, direction="backward",
                start=end - minutes * 60 * 10**9, end=end)["data"]["result"]
    seen = Counter()
    for stream in data:
        for _, line in stream["values"]:
            try:
                e = json.loads(line)
            except ValueError:
                seen[line[:200]] += 1     # not JSON: keep it raw (a crash traceback, say)
                continue
            slow = float(e.pop("duration_ms", 0) or 0) >= 1000   # dropped so equal requests collapse into one line
            if e.get("level") == "INFO" and int(e.get("status", 0)) < 400 and not slow:
                continue                  # fast, healthy traffic says nothing
            if slow:
                e["slow"] = "over 1 s"
            e.pop("ts", None)
            seen[json.dumps(e)[:300]] += 1
    return [f"{n}x {line}" for line, n in seen.most_common(top)] or ["(no warnings, errors or slow requests)"]


def resolved(age_minutes, pod_ready):
    """A warning is old news if it stopped over 3 min ago (alerts fire within ~100 s) and its pod is
    ready again or gone (None). Such leftovers made the AI blame healthy services (Phases 7-9)."""
    return age_minutes > 3 and pod_ready is not False


def kubernetes(service):
    from kubernetes import client, config  # imported here so evals/tests run without the package
    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()
    core, custom = client.CoreV1Api(), client.CustomObjectsApi()
    now = datetime.now(timezone.utc)
    minutes = lambda t: (now - t).total_seconds() / 60        # noqa: E731
    ago = lambda t: f"{int(minutes(t))}m ago" if t else "?"   # noqa: E731
    out, ready = [], {}
    for p in core.list_namespaced_pod(NS).items:
        if p.status.phase == "Succeeded":
            continue                      # finished Jobs
        ready[p.metadata.name] = bool(p.status.container_statuses) and all(c.ready for c in p.status.container_statuses)
        for c in p.status.container_statuses or []:
            last = c.last_state.terminated
            waiting = c.state.waiting.reason if c.state.waiting else ""
            # Only recent exits: a lifetime restart count or an hours-old exit code reads like a current problem.
            recent = last and last.finished_at and minutes(last.finished_at) < 15
            out.append(f"pod {p.metadata.name} (started {ago(p.status.start_time)}): ready={c.ready} {waiting}"
                       + (f" last_exit={last.reason}/{last.exit_code} {ago(last.finished_at)}" if recent else ""))
            if waiting == "CrashLoopBackOff" and p.metadata.labels.get("app") == service:
                tail = core.read_namespaced_pod_log(p.metadata.name, NS, container=c.name, previous=True, tail_lines=3)
                out += [f"  previous log: {line[:200]}" for line in tail.splitlines()]
    cutoff = now - timedelta(minutes=15)
    events = [e for e in core.list_namespaced_event(NS, field_selector="type=Warning").items
              if (e.last_timestamp or e.event_time or cutoff) > cutoff
              and not resolved(minutes(e.last_timestamp or e.event_time), ready.get(e.involved_object.name))]
    events.sort(key=lambda e: e.last_timestamp or e.event_time)
    # The age matters: probe failures while a new pod starts are normal, not the incident.
    out += [f"event {ago(e.last_timestamp or e.event_time)} {e.reason} {e.involved_object.name} (x{e.count or 1}): "
            f"{e.message[:150]}" for e in events][-8:]
    try:
        ro = custom.get_namespaced_custom_object("argoproj.io", "v1alpha1", NS, "rollouts", service)
        s = ro.get("status", {})
        out.append(f"rollout {service}: phase={s.get('phase')} step={s.get('currentStepIndex')} "
                   f"canary_in_progress={s.get('currentPodHash') != s.get('stableRS')} aborted={s.get('abort', False)}")
    except client.ApiException:
        pass                              # postgres/valkey are not Rollouts
    return out


def recent_commits(n=5):
    # Public repo: the unauthenticated GitHub API (60 calls/hour) is enough at one call per incident.
    data = _get(f"https://api.github.com/repos/{REPO}/commits", per_page=n)
    return [f"{c['commit']['author']['date']} {c['commit']['message'].splitlines()[0][:100]}" for c in data]


def gather(alert, service):
    """All evidence as one text block. A failing tool is reported, not fatal: triage goes on with the rest."""
    sections = {"metrics": metrics, "logs": lambda: logs(service), "kubernetes": lambda: kubernetes(service),
                "recent_commits": recent_commits}
    text = [f"alert: {alert} on service {service}"]
    for name, fn in sections.items():
        try:
            lines = fn()
        except Exception as exc:          # noqa: BLE001 - one broken source must not stop triage
            lines = [f"(unavailable: {type(exc).__name__})"]
        text += [f"## {name}", *lines]
    return "\n".join(text)
