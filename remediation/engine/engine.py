"""Runbook engine core: alert -> runbook -> safety checks -> (approval) -> action -> verify -> undo/escalate.

Nothing here talks to the cluster: it calls `ops` (ops.py in the cluster, a fake in the tests).
Every decision, including "did nothing and why", goes to the append-only audit log.
"""
import json
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import protect
import yaml
from outside import Outside

ACTIONS = {"restart", "restart_and_requeue", "scale_up", "abort_rollout"}
RISKS = {"low", "medium", "high"}
BUSY = "another action on this service is still running"


@dataclass
class Runbook:
    id: str
    description: str
    risk: str                 # low runs on its own; medium/high wait for a human
    action: str               # one of ACTIONS, implemented in Engine.execute
    targets: list             # blast radius: the only services it may touch
    cooldown_minutes: int
    verify_timeout_seconds: int = 300
    max_replicas: int = 0     # scale_up only
    kinds: tuple = ("api", "worker")   # outside the demo: the kinds of service it fits


def load_runbooks(folder):
    """Read runbooks/*.yaml and rules.yaml; refuse to start on anything malformed."""
    books = {}
    for f in sorted(Path(folder).glob("*.yaml")):
        if f.name == "rules.yaml":
            continue
        rb = Runbook(**yaml.safe_load(f.read_text()))
        if rb.risk not in RISKS or rb.action not in ACTIONS:
            raise ValueError(f"{f.name}: bad risk {rb.risk!r} or action {rb.action!r}")
        if rb.action == "scale_up" and rb.max_replicas < 1:
            raise ValueError(f"{f.name}: scale_up needs max_replicas")
        books[rb.id] = rb
    rules = yaml.safe_load((Path(folder) / "rules.yaml").read_text())
    for alert, rule in rules.items():
        if rule["runbook"] not in books:
            raise ValueError(f"rules.yaml: {alert} points at unknown runbook {rule['runbook']}")
    return books, rules


def safe(text, limit=300):
    """Model text going to Slack came from untrusted logs: no links, no Slack markup, short."""
    text = re.sub(r"https?://\S+|www\.\S+", "[link removed]", str(text))
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")[:limit]


def same(token, given):
    """In constant time. As bytes, because compare_digest raises on text that isn't ASCII."""
    return secrets.compare_digest(token.encode(), given.encode())


class Engine(Outside):
    # Approvals expire (12 min) before Alertmanager re-sends a firing alert (repeat_interval 15 min), or both start a fix.
    def __init__(self, runbooks, rules, ops, audit_path, dry_run=False, max_actions_per_hour=6,
                 approval_ttl_seconds=720, public_url="http://localhost:8090",
                 settle_seconds=30, poll_seconds=15, clear_seconds=60, demo=True, max_per_service=3,
                 look_twice_seconds=20, wait_for_dependency_seconds=600):
        self.runbooks, self.rules, self.ops = runbooks, rules, ops
        self.audit_path = Path(audit_path)
        self.dry_run = dry_run
        self.max_actions_per_hour = max_actions_per_hour
        self.approval_ttl = approval_ttl_seconds
        self.public_url = public_url
        self.settle, self.poll, self.clear = settle_seconds, poll_seconds, clear_seconds
        self.demo = demo                          # False: the demo's namespace is an outside one like any other
        self.max_per_service = max_per_service    # actions an hour on one service outside the demo
        self.look_twice, self.wait_for_dependency = look_twice_seconds, wait_for_dependency_seconds
        self.lock = threading.Lock()
        self.busy = set()          # services with an action running right now
        self.approvals = {}        # approval id -> pending request (in memory: a restart expires them all)
        self.failed = {}           # (runbook id, service) -> when it last didn't help
        self.end_half_written_line()
        self.history = self._load_history()   # (ts, runbook id, service) of every action started
        self.report_lost_approvals()

    # ---- audit log ----
    def audit(self, event, **fields):
        line = json.dumps({"ts": round(time.time(), 3), "event": event, **fields})
        with self.lock, self.audit_path.open("a") as f:   # "a" = append only, never rewrite
            f.write(line + "\n")
        print(line, flush=True)    # also on stdout, so Loki keeps a copy

    def end_half_written_line(self):
        """After a crash in the middle of a line, the next event would become a part of it and be lost too."""
        if self.audit_path.exists() and self.audit_path.read_bytes()[-1:] not in (b"", b"\n"):
            with self.audit_path.open("a") as f:
                f.write("\n")

    def _load_history(self):
        """Rebuild cooldown/rate-limit state from the audit log, so a restart doesn't reset them."""
        cutoff = time.time() - 86400
        events = self.read_audit()
        self.failed = {(e["runbook"], e["service"]): e["ts"] for e in events if e["event"] == "verify_failed"}
        return [(e["ts"], e["runbook"], e["service"]) for e in events
                if e["event"] == "action_started" and e["ts"] > cutoff]

    def read_audit(self):
        """Every event so far. A half-written line, after a crash, is skipped."""
        events = []
        for line in self.audit_path.read_text().splitlines() if self.audit_path.exists() else ():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        return events

    def report_lost_approvals(self):
        """Open requests live in memory, so a restart ends them. Say so: an approval never disappears silently."""
        open_ = {}
        for e in self.read_audit():
            if e["event"] == "approval_requested":
                open_[e["approval"]] = e
            elif e["event"] in ("approved", "rejected", "approval_expired"):
                open_.pop(e.get("approval"), None)
        for aid, e in open_.items():
            ids = {key: e.get(key) for key in ("incident", "alert", "runbook", "service")}
            self.audit("approval_expired", approval=aid, reason="the engine restarted", **ids)
            self.ops.notify(f":hourglass: {ids['alert']}: the engine restarted, so the approval for {ids['runbook']} on "
                            f"{ids['service']} is gone and nothing was done. It asks again if the alert still fires.")

    # ---- entry points ----
    def handle_alert(self, alert):
        """One alert from an Alertmanager webhook. The payload is only a hint: it is re-checked in Prometheus."""
        labels = alert.get("labels", {})
        name, status = labels.get("alertname", "?"), alert.get("status", "?")
        incident = uuid.uuid4().hex[:8]
        namespace = labels.get("namespace", "demo")
        # A service outside the demo is written "namespace/name" from here on, so equal names never get mixed up
        if namespace != "demo" or not self.demo:
            return self.handle_outside(incident, name, f"{namespace}/{labels.get('service')}", status)
        self.audit("alert_received", incident=incident, alert=name, service=labels.get("service"), status=status)
        if status != "firing":
            return "ignored"
        rule = self.rules.get(name)
        service = labels.get("service")
        if not service:
            self.audit("blocked", incident=incident, alert=name, reason="the alert names no service")
            self.ops.notify(f":no_entry: {safe(name, 80)}: the alert names no service. Needs a human.")
            return "blocked"
        # Only names from our own list go into a query here: the label is still unchecked text
        if service in protect.DEMO and (cause := self.cause_or_look_again(service, protect.DEMO[service].depends_on)) \
                and (done := self.wait_for(dict(incident=incident, alert=name, service=service), cause[1])):
            return done
        rule_pick = (rule["runbook"], rule.get("service", service)) if rule else None
        diag = self.ask_agent(incident, name, service, rule_pick)
        # The AI may only redirect a fix through a human: a pick that differs from rules.yaml (or an
        # alert rules.yaml has no runbook for) always waits for approval. "none" or no answer = rules.
        if diag and diag["runbook"] != "none" and (diag["runbook"], diag["service"]) != rule_pick:
            return self.propose(incident, name, diag["runbook"], diag["service"], alert_service=service,
                                force_approval=True, fallback=rule_pick)
        if not rule:
            self.audit("no_runbook", incident=incident, alert=name)
            self.ops.notify(f":mag: {name} ({service}): no runbook, needs a human.")
            return "no_runbook"
        return self.propose(incident, name, *rule_pick, alert_service=service)

    def ask_agent(self, incident, alert, service, rule_pick, needs=()):
        """Ask the triage agent for a diagnosis. Advice only: any failure just means rules.yaml decides."""
        catalog = [{"id": r.id, "description": r.description, "risk": r.risk,
                    "targets": [service, *needs] if "/" in service else r.targets} for r in self.runbooks.values()]
        rule = {"runbook": rule_pick[0], "service": rule_pick[1]} if rule_pick else None
        try:
            d = self.ops.triage({"alert": alert, "service": service, "runbooks": catalog, "rule": rule, "needs": list(needs)})
            if not d:
                return None          # no agent configured
            if not (isinstance(d.get("runbook"), str) and isinstance(d.get("service"), str)):
                raise ValueError("malformed answer")    # the agent is checked too, not trusted
            keep = ("provider", "runbook", "service", "confidence", "root_cause", "tokens", "seconds", "fallbacks")
            self.audit("triage", incident=incident, alert=alert, **{k: d.get(k) for k in keep})
            if d.get("provider") != "rules":
                self.ops.notify(f":robot_face: {alert} on {service}: diagnosis by {safe(d['provider'], 60)} "
                                f"(confidence {float(d['confidence']):.0%}): {safe(d['summary'])} "
                                f"Root cause: {safe(d['root_cause'])} "
                                f"Suggests: {safe(d['runbook'], 40)} on {safe(d['service'], 40) or '-'}.")
        except Exception as exc:     # agent down, slow or broken: carry on without it
            self.audit("triage_failed", incident=incident, alert=alert, error=str(exc)[:200])
            return None
        return d

    def propose(self, incident, alert, runbook_id, service, alert_service=None, force_approval=False, fallback=None):
        """Run or queue a runbook on `service`. `alert_service` is the alert's own service label, which can
        differ (DB alert -> fix api). The AI agent's picks come through here too: same checks, and
        force_approval makes even a low-risk runbook wait for a human; `fallback` is the rules.yaml pick
        that runs instead if the AI's suggestion is blocked, rejected or left to expire."""
        alert_service = alert_service or service
        rb = self.runbooks.get(runbook_id)
        reason = "unknown runbook" if rb is None else self.check(rb, service, alert, alert_service)
        if reason:
            self.audit("blocked", incident=incident, alert=alert, runbook=runbook_id, service=service, reason=reason)
            if fallback:     # only the AI's pick is blocked: do what rules.yaml would have done without the AI
                return self.propose(incident, alert, *fallback, alert_service=alert_service)
            self.tell_blocked(alert, runbook_id, service, reason)
            return "blocked"
        if rb.risk == "low" and not force_approval:
            self.run(incident, alert, rb, service, alert_service)
            return "done"
        self.request_approval(incident, alert, rb, service, alert_service, ai=force_approval, fallback=fallback)
        return "pending"

    def tell_blocked(self, alert, runbook_id, service, reason):
        then = "No action needed yet." if reason == BUSY else "Needs a human."
        self.ops.notify(f":no_entry: {alert}: {runbook_id} on {service} blocked ({reason}). {then}")

    # ---- safety checks ----
    def check(self, rb, service, alert, alert_service):
        """Return why the runbook must NOT run, or None if it may."""
        # Allowlist checks first: they also keep webhook text out of the PromQL query below.
        if not re.fullmatch(r"(Demo|Service)[A-Za-z]+", alert):   # our own alerts only; also keeps the PromQL safe
            return f"unknown alert {alert!r}"
        if not re.fullmatch(r"([a-z0-9-]+/)?[a-z0-9-]+", alert_service or ""):
            return f"bad service label {alert_service!r}"
        if "/" in service:
            if reason := self.not_allowed(rb, service):
                return reason
        elif service not in rb.targets:
            return f"{service!r} is outside this runbook's targets {rb.targets}"
        now = time.time()
        with self.lock:
            if service in self.busy:
                return BUSY
            last = [ts for ts, rid, svc in self.history if rid == rb.id and svc == service]
            if last and now - max(last) < rb.cooldown_minutes * 60:
                return f"cooldown: ran {int(now - max(last))}s ago (cooldown {rb.cooldown_minutes} min)"
            if sum(1 for ts, _, _ in self.history if now - ts < 3600) >= self.max_actions_per_hour:
                return f"rate limit: {self.max_actions_per_hour} actions in the last hour"
            if "/" in service:
                if sum(1 for ts, _, svc in self.history if svc == service and now - ts < 3600) >= self.max_per_service:
                    return f"limit for one service: {self.max_per_service} actions in the last hour"
                if now - self.failed.get((rb.id, service), 0) < 3600:
                    return "the same fix didn't help less than an hour ago"
        try:
            if not self.ops.alert_firing(alert, alert_service):
                return "alert is not firing in Prometheus (stale or fake webhook)"
            if rb.action == "scale_up" and self.ops.replicas(service) >= self.replica_limit(rb, service):
                return f"already at max_replicas {self.replica_limit(rb, service)}"
            if rb.action == "abort_rollout" and not self.ops.rollout_in_progress(service):
                return "no canary in progress to abort"
        except Exception as exc:     # Prometheus or the API server is down: say so, don't lose the alert
            return f"could not check the cluster ({type(exc).__name__})"
        return None

    def maybe_firing(self, alert, service, if_unknown=True):
        """Like ops.alert_firing, but an unreachable Prometheus counts as "still firing": never call that fixed."""
        try:
            return self.ops.alert_firing(alert, service)
        except Exception:
            return if_unknown

    # ---- doing it ----
    def run(self, incident, alert, rb, service, alert_service=None, approved=False):
        # check() ran without holding the lock, so two alerts at once could both pass it:
        # take the slot and re-count the rate limit here, atomically.
        now = time.time()
        with self.lock:
            full = sum(1 for ts, _, _ in self.history if now - ts < 3600) >= self.max_actions_per_hour
            reason = BUSY if service in self.busy else \
                f"rate limit: {self.max_actions_per_hour} actions in the last hour" if full else None
            if not reason:
                self.busy.add(service)
                self.history.append((now, rb.id, service))
        ids = dict(incident=incident, alert=alert, runbook=rb.id, service=service)
        if reason:
            self.audit("blocked", reason=f"lost a race: {reason}", **ids)
            self.tell_blocked(alert, rb.id, service, reason)
            return
        self.audit("action_started", dry_run=self.dry_run, **ids)
        try:
            if self.dry_run:
                self.audit("dry_run", would=f"{rb.action} {service}", **ids)
                self.ops.notify(f":test_tube: [dry run] would run {rb.id} on {service} for {alert}.")
                return
            # Once more, right before acting: somebody may have turned protection down since the alert came
            if "/" in service and (reason := self.not_allowed(rb, service, approved)):
                self.audit("stopped", reason=reason, **ids)
                self.ops.notify(f":no_entry: {alert}: {rb.id} on {service} stopped before acting ({reason}). Needs a human.")
                return
            undo = self.execute(rb, service, ids)
            if self.verify(alert, alert_service or service, rb.verify_timeout_seconds):
                self.audit("verified", **ids)
                self.ops.notify(f":white_check_mark: {alert} on {service}: ran {rb.id}, alert cleared.")
                return
            self.audit("verify_failed", **ids)
            self.failed[rb.id, service] = time.time()
            if undo:
                undo()
                self.audit("undone", **ids)
            self.ops.notify(f":rotating_light: {alert} on {service}: {rb.id} did not fix it"
                            f"{' (undone)' if undo else ''}. Needs a human.")
        except Exception as exc:     # any failure: record it and hand over to a human
            self.audit("action_failed", error=str(exc), **ids)
            self.ops.notify(f":rotating_light: {rb.id} on {service} failed: {exc}. Needs a human.")
        finally:
            with self.lock:
                self.busy.discard(service)
            self.end_used_up_suggestions(rb.id, service)

    def execute(self, rb, service, ids):
        """Do the action. Returns a function that undoes it, or None if it can't be undone."""
        undo = None
        if rb.action == "restart":
            self.ops.restart(service)
        elif rb.action == "restart_and_requeue":
            # Requeue first: the hung worker keeps its job in memory, not in `processing`, so the
            # new pod picks the job up from `jobs`. (Orders are idempotent if one is done twice.)
            self.audit("requeued", jobs=self.ops.requeue_stuck(service), **ids)
            self.ops.restart(service)
        elif rb.action == "scale_up":
            before = self.ops.replicas(service)
            self.ops.scale(service, min(before + 1, self.replica_limit(rb, service)))
            undo = lambda: self.ops.scale(service, before)  # noqa: E731
        elif rb.action == "abort_rollout":
            self.ops.abort_rollout(service)
        self.audit("action_done", **ids)
        return undo

    def verify(self, alert, service, timeout):
        """Fixed = the alert stays clear in Prometheus for `clear` seconds before the timeout."""
        time.sleep(self.settle)        # give the new pods and the metric windows time to move
        deadline, clear_since = time.time() + timeout, None
        while time.time() < deadline:
            if self.maybe_firing(alert, service):
                clear_since = None
            else:
                clear_since = clear_since or time.time()
                if time.time() - clear_since >= self.clear:
                    return True
            time.sleep(self.poll)
        return False

    # ---- approvals (medium/high risk) ----
    def request_approval(self, incident, alert, rb, service, alert_service, ai=False, fallback=None):
        aid, token = uuid.uuid4().hex[:12], secrets.token_urlsafe(24)
        expires = time.time() + self.approval_ttl
        with self.lock:
            self.approvals[aid] = dict(token=token, expires=expires, incident=incident, alert=alert,
                                       runbook=rb.id, risk=rb.risk, service=service, alert_service=alert_service,
                                       description=rb.description, fallback=fallback,
                                       if_rejected_or_expired=f"{fallback[0]} on {fallback[1]} (rules.yaml)"
                                       if fallback else "nothing")
        # the token is never written to the audit log
        self.audit("approval_requested", incident=incident, alert=alert, runbook=rb.id, service=service, ai=ai,
                   approval=aid, expires=round(expires))
        # nobody clicks -> the rules.yaml fix still runs (Phase 8), or a human hears that nothing was done
        timer = threading.Timer(self.approval_ttl, self.expire, args=(aid,))
        timer.daemon = True
        timer.start()
        otherwise = f"; then {fallback[0]} on {fallback[1]} runs instead" if fallback else ""
        rule = self.rules.get(alert, {}).get("runbook")
        why = f"{rb.risk}-risk runbook" if not ai else "it wants to be asked first about" \
            if "/" in service and rb.id == rule and service == alert_service else "AI suggestion (differs from rules.yaml)"
        self.ops.notify(f":warning: {alert} on {service}: {why} {rb.id} needs approval "
                        f"(expires in {self.approval_ttl // 60} min{otherwise}): {self.public_url}/approvals/{aid}?token={token}")

    def get_approval(self, aid, token):
        a = self.approvals.get(aid)
        if a and same(a["token"], token) and time.time() < a["expires"]:
            return a
        return None

    def end_used_up_suggestions(self, runbook_id, service):
        """This fix just ran for another alert, so an AI suggestion to run it again is pointless (cooldown).
        If its own alert still fires, don't wait for a click: expire it now, which runs the rules.yaml fix."""
        with self.lock:
            used_up = [(aid, a) for aid, a in self.approvals.items() if a["fallback"] and a["risk"] != "high"
                       and (a["runbook"], a["service"]) == (runbook_id, service)]
        for aid, a in used_up:       # Prometheus down: leave it to the normal expiry
            if self.maybe_firing(a["alert"], a["alert_service"], if_unknown=False):
                self.expire(aid, reason="the suggested fix already ran and the alert is still firing")

    def expire(self, aid, reason="nobody answered in time"):
        with self.lock:
            a = self.approvals.pop(aid, None)
        if a:                    # None = already approved, rejected or ended early
            self.on_expired(a, aid, reason)

    def on_expired(self, a, aid, reason="nobody answered in time"):
        self.audit("approval_expired", incident=a["incident"], alert=a["alert"], runbook=a["runbook"],
                   service=a["service"], approval=aid, reason=reason)
        # Cleared in the meantime = nothing left to fix; don't bother anyone with a "blocked" message.
        if not self.maybe_firing(a["alert"], a["alert_service"]):
            return
        if a["fallback"]:
            self.propose(a["incident"], a["alert"], *a["fallback"], alert_service=a["alert_service"])
        else:
            self.ops.notify(f":hourglass: {a['alert']}: nobody answered the approval for {a['runbook']} on "
                            f"{a['service']}, so nothing was done. Needs a human.")

    def on_blocked(self, a, reason):
        """Approved, but the safety checks refused it. The alert must not end there: run the rules.yaml fix, or say so."""
        if not self.maybe_firing(a["alert"], a["alert_service"]):
            return
        if a["fallback"]:
            self.propose(a["incident"], a["alert"], *a["fallback"], alert_service=a["alert_service"])
        else:
            self.tell_blocked(a["alert"], a["runbook"], a["service"], reason)

    def decide(self, aid, token, approve, by=None):
        """Approve or reject. Single use: the request is removed whatever the outcome.
        `by` = somebody the website signed in: main.py has checked the website's own token instead."""
        with self.lock:
            a = self.approvals.get(aid)
            if not a or not (by or same(a["token"], token)):
                return "invalid"
            del self.approvals[aid]
        ids = dict(incident=a["incident"], alert=a["alert"], runbook=a["runbook"], service=a["service"], approval=aid)
        if by:
            ids["by"] = by
        if time.time() >= a["expires"]:
            threading.Thread(target=self.on_expired, args=(a, aid), daemon=True).start()
            return "expired"
        if not approve:
            self.audit("rejected", **ids)
            self.ops.notify(f":x: {a['runbook']} on {a['service']} rejected.")
            if a["fallback"]:     # an AI suggestion was turned down: do what rules.yaml would have done
                args = (a["incident"], a["alert"], *a["fallback"], a["alert_service"])
                threading.Thread(target=self.propose, args=args, daemon=True).start()
                return f"rejected; running the rules.yaml fix instead: {a['if_rejected_or_expired']}"
            return "rejected"
        self.audit("approved", **ids)
        rb = self.runbooks[a["runbook"]]
        reason = self.check(rb, a["service"], a["alert"], a["alert_service"])   # the world may have changed while we waited
        if reason:
            self.audit("blocked", reason=reason, **ids)
            threading.Thread(target=self.on_blocked, args=(a, reason), daemon=True).start()
            return f"blocked: {reason}"
        args = (a["incident"], a["alert"], rb, a["service"], a["alert_service"], True)
        threading.Thread(target=self.run, args=args, daemon=True).start()
        return "approved"
