"""Safety behaviour of the runbook engine, against a fake cluster (no Kubernetes needed)."""
import dataclasses
import inspect
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
from engine import Engine, load_runbooks, safe  # noqa: E402

RUNBOOKS, RULES = load_runbooks(ROOT / "runbooks")   # the real files: also checks they load


class FakeOps:
    def __init__(self, firing=True, clears=True):
        self.firing, self.clears = firing, clears
        self.calls, self.messages, self.reps = [], [], 1
        self.in_progress = True
        self.diagnosis = None      # what the fake triage agent answers (None = no agent)

    def triage(self, request):
        if isinstance(self.diagnosis, Exception):
            raise self.diagnosis
        return self.diagnosis

    def alert_firing(self, alert, service):
        return self.firing

    def restart(self, service):
        self.calls.append(("restart", service))
        if self.clears:
            self.firing = False

    def troubles(self, service):
        return []

    def requeue_stuck(self, service):
        self.calls.append(("requeue",))
        return 2

    def replicas(self, service):
        return self.reps

    def scale(self, service, n):
        self.calls.append(("scale", service, n))
        self.reps = n

    def rollout_in_progress(self, service):
        return self.in_progress

    def abort_rollout(self, service):
        self.calls.append(("abort", service))
        self.firing = False

    def notify(self, text):
        self.messages.append(text)


def make(tmp_path, ops=None, **kw):
    ops = ops or FakeOps()
    kw = {"settle_seconds": 0, "poll_seconds": 0, "clear_seconds": 0, "look_twice_seconds": 0, **kw}
    return Engine(RUNBOOKS, RULES, ops, tmp_path / "audit.jsonl", **kw), ops


def alert(name, service, status="firing"):
    return {"status": status, "labels": {"alertname": name, "service": service}}


def events(tmp_path):
    return [line.split('"event": "')[1].split('"')[0] for line in (tmp_path / "audit.jsonl").read_text().splitlines()]


def test_low_risk_runs_and_verifies(tmp_path):
    eng, ops = make(tmp_path)
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "done"
    assert ops.calls == [("restart", "api")]
    assert "verified" in events(tmp_path)


class PostgresAlertOps(FakeOps):
    """Like Prometheus: the DB alert carries service=postgres, never service=api."""
    def alert_firing(self, alert, service):
        return self.firing and service == "postgres"


def test_rule_can_override_target(tmp_path):
    # Regression: the engine used to look for the alert under the *target* (api) and blocked itself.
    eng, ops = make(tmp_path, PostgresAlertOps())
    assert eng.handle_alert(alert("DemoDBConnectionsExhausted", "postgres")) == "done"
    assert ops.calls == [("restart", "api")]
    assert "verified" in events(tmp_path)


def test_bad_alert_label_is_blocked(tmp_path):
    eng, ops = make(tmp_path)
    assert eng.handle_alert(alert("DemoDBConnectionsExhausted", 'x"} or vector(1) #')) == "blocked"
    assert ops.calls == []


def test_worker_requeues_before_restart(tmp_path):
    eng, ops = make(tmp_path)
    eng.handle_alert(alert("DemoWorkerQueueBacklog", "worker"))
    assert ops.calls == [("requeue",), ("restart", "worker")]


def test_alert_not_firing_in_prometheus_is_blocked(tmp_path):
    eng, ops = make(tmp_path, FakeOps(firing=False))   # e.g. a forged webhook
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "blocked"
    assert ops.calls == []


def test_target_outside_blast_radius_is_blocked(tmp_path):
    eng, ops = make(tmp_path)
    assert eng.handle_alert(alert("DemoHighErrorRate", "postgres")) == "blocked"
    assert eng.propose("x", "DemoHighErrorRate", "restart-service", 'api"} or vector(1) #') == "blocked"
    assert ops.calls == []


def test_unknown_alert_and_resolved_do_nothing(tmp_path):
    eng, ops = make(tmp_path)
    assert eng.handle_alert(alert("DemoContainerOOMKilled", "api")) == "no_runbook"
    assert eng.handle_alert(alert("DemoHighErrorRate", "api", status="resolved")) == "ignored"
    assert ops.calls == []


def test_cooldown_blocks_second_run(tmp_path):
    eng, ops = make(tmp_path)
    eng.handle_alert(alert("DemoHighErrorRate", "api"))
    ops.firing = True
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "blocked"
    assert "cooldown" in ops.messages[-1]


def test_cooldown_survives_restart(tmp_path):
    eng, ops = make(tmp_path)
    eng.handle_alert(alert("DemoHighErrorRate", "api"))
    eng2, ops2 = make(tmp_path)                       # new process, same audit log
    assert eng2.handle_alert(alert("DemoHighErrorRate", "api")) == "blocked"


def test_global_rate_limit(tmp_path):
    eng, ops = make(tmp_path, max_actions_per_hour=2)
    for svc in ("frontend", "api"):
        ops.firing = True
        eng.handle_alert(alert("DemoHighErrorRate", svc))
    ops.firing = True
    assert eng.handle_alert(alert("DemoHighErrorRate", "worker")) == "blocked"
    assert "rate limit" in ops.messages[-1]


def test_dry_run_changes_nothing(tmp_path):
    eng, ops = make(tmp_path, dry_run=True)
    eng.handle_alert(alert("DemoHighErrorRate", "api"))
    assert ops.calls == [] and "dry_run" in events(tmp_path)


def test_failed_verify_undoes_and_escalates(tmp_path):
    ops = FakeOps(clears=False)
    eng, _ = make(tmp_path, ops)
    quick = dataclasses.replace(RUNBOOKS["scale-up"], verify_timeout_seconds=0)
    eng.run("x", "DemoHighLatency", quick, "api")   # verify can never pass
    assert ops.calls == [("scale", "api", 2), ("scale", "api", 1)]
    assert events(tmp_path)[-2:] == ["verify_failed", "undone"]
    assert "Needs a human" in ops.messages[-1]


def test_verify_times_out(tmp_path):
    eng, ops = make(tmp_path, FakeOps(clears=False))
    assert eng.verify("DemoHighErrorRate", "api", timeout=0) is False


def approval_link(ops):
    aid, token = ops.messages[-1].split("/approvals/")[1].split("?token=")
    return aid, token


def test_high_risk_waits_then_runs_once(tmp_path):
    eng, ops = make(tmp_path)
    assert eng.handle_alert(alert("DemoCrashLooping", "frontend")) == "pending"
    assert ops.calls == []
    aid, token = approval_link(ops)
    assert eng.decide(aid, "wrong-token", True) == "invalid"
    assert eng.decide(aid, "é", True) == "invalid" and eng.get_approval(aid, "é") is None   # was a crash
    assert eng.decide(aid, token, True) == "approved"
    assert eng.decide(aid, token, True) == "invalid"          # single use
    deadline = time.time() + 5
    while not ops.calls and time.time() < deadline:            # runs in a background thread
        time.sleep(0.01)
    assert ops.calls == [("abort", "frontend")]
    assert token not in (tmp_path / "audit.jsonl").read_text()


def test_expired_approval_does_nothing(tmp_path):
    eng, ops = make(tmp_path)
    eng.handle_alert(alert("DemoCrashLooping", "frontend"))
    aid, token = approval_link(ops)
    eng.approvals[aid]["expires"] = 0
    assert eng.get_approval(aid, token) is None
    assert eng.decide(aid, token, True) == "expired"
    assert ops.calls == []


def test_abort_needs_a_canary(tmp_path):
    ops = FakeOps()
    ops.in_progress = False
    eng, _ = make(tmp_path, ops)
    assert eng.handle_alert(alert("DemoCrashLooping", "frontend")) == "blocked"


def test_bad_runbook_refused(tmp_path):
    (tmp_path / "bad.yaml").write_text("id: x\ndescription: x\nrisk: none\naction: rm\ntargets: []\ncooldown_minutes: 1\n")
    (tmp_path / "rules.yaml").write_text("{}")
    with pytest.raises(ValueError):
        load_runbooks(tmp_path)


def test_rate_limit_holds_when_alerts_race(tmp_path):
    # Two alerts at once: both pass check() before either is counted. run() must still stop the second.
    eng, ops = make(tmp_path, max_actions_per_hour=1)
    rb = RUNBOOKS["restart-service"]
    assert eng.check(rb, "frontend", "DemoHighErrorRate", "frontend") is None
    assert eng.check(rb, "api", "DemoHighErrorRate", "api") is None
    eng.run("a", "DemoHighErrorRate", rb, "frontend")
    eng.run("b", "DemoHighErrorRate", rb, "api")
    assert ops.calls == [("restart", "frontend")]
    assert "rate limit" in ops.messages[-1] and "Needs a human" in ops.messages[-1]   # its alert must not end silently


# ---- the AI triage agent (Phase 7): advice only ----
def diag(runbook, service, provider="groq/m"):
    return {"provider": provider, "runbook": runbook, "service": service, "confidence": 0.9,
            "summary": "s", "root_cause": "r", "tokens": 1, "seconds": 1}


def test_ai_agreeing_with_rules_runs_automatically(tmp_path):
    eng, ops = make(tmp_path)
    ops.diagnosis = diag("restart-service", "api")
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "done"
    assert ops.calls == [("restart", "api")] and "triage" in events(tmp_path)


def test_ai_disagreeing_with_rules_needs_a_human(tmp_path):
    eng, ops = make(tmp_path)
    ops.diagnosis = diag("restart-service", "api")      # alert is on frontend, AI blames api
    assert eng.handle_alert(alert("DemoHighLatency", "frontend")) == "pending"
    assert ops.calls == [] and "AI suggestion" in ops.messages[-1]


def test_ai_pick_for_alert_without_rule_needs_a_human(tmp_path):
    eng, ops = make(tmp_path)
    ops.diagnosis = diag("restart-service", "api")
    assert eng.handle_alert(alert("DemoContainerOOMKilled", "api")) == "pending"
    assert ops.calls == []


@pytest.mark.parametrize("answer", [diag("none", ""), RuntimeError("agent down"),
                                    {"runbook": ["restart-service"], "service": "api"}])
def test_ai_none_failure_or_garbage_falls_back_to_rules(tmp_path, answer):
    eng, ops = make(tmp_path)
    ops.diagnosis = answer
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "done"
    assert ops.calls == [("restart", "api")]


def test_ai_pick_still_gets_the_safety_checks(tmp_path):
    eng, ops = make(tmp_path)
    ops.diagnosis = diag("restart-service", "postgres")    # outside the runbook's targets
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "done"
    assert ops.calls == [("restart", "api")] and "blocked" in events(tmp_path)    # rules.yaml's fix, never postgres


def test_model_text_is_defanged_for_slack():
    out = safe("click <https://evil.example|approve> or www.evil.example now")
    assert "evil" not in out and "<" not in out


def test_blocked_ai_suggestion_runs_the_rules_fix(tmp_path):
    # Regression (live test 2026-12-23): AI blamed the busy worker, so the broken api was never restarted.
    eng, ops = make(tmp_path)
    eng.busy.add("worker")
    ops.diagnosis = diag("restart-worker-requeue", "worker")
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "done"
    assert ops.calls == [("restart", "api")]


def test_rejecting_an_ai_suggestion_runs_the_rules_fix(tmp_path):
    eng, ops = make(tmp_path)
    ops.diagnosis = diag("restart-service", "api")      # AI blames api, rules.yaml says frontend
    assert eng.handle_alert(alert("DemoHighErrorRate", "frontend")) == "pending"
    aid, token = approval_link(ops)
    assert eng.decide(aid, token, False).startswith("rejected; running the rules.yaml fix")
    deadline = time.time() + 5
    while not ops.calls and time.time() < deadline:            # runs in a background thread
        time.sleep(0.01)
    assert ops.calls == [("restart", "frontend")]


def test_rejecting_a_normal_approval_runs_nothing(tmp_path):
    eng, ops = make(tmp_path)
    eng.handle_alert(alert("DemoCrashLooping", "frontend"))
    aid, token = approval_link(ops)
    assert eng.decide(aid, token, False) == "rejected"
    time.sleep(0.05)
    assert ops.calls == []


def wait_for(condition):
    deadline = time.time() + 5
    while not condition() and time.time() < deadline:          # timers and fixes run in background threads
        time.sleep(0.01)
    assert condition()


def test_ignored_ai_suggestion_runs_the_rules_fix_on_expiry(tmp_path):
    # Regression (Phase 8 network-delay): AI disagreed, nobody clicked, nothing was ever fixed.
    eng, ops = make(tmp_path, approval_ttl_seconds=0.2)
    ops.diagnosis = diag("restart-service", "api")      # AI blames api, rules.yaml says frontend
    assert eng.handle_alert(alert("DemoHighLatency", "frontend")) == "pending"
    assert ops.calls == []                              # not before the link expires
    wait_for(lambda: "verified" in events(tmp_path))
    assert ops.calls == [("restart", "frontend")] and "approval_expired" in events(tmp_path)


def test_expiry_after_the_alert_cleared_is_silent(tmp_path):
    eng, ops = make(tmp_path, approval_ttl_seconds=0.1)
    ops.diagnosis = diag("restart-service", "api")
    eng.handle_alert(alert("DemoHighLatency", "frontend"))
    ops.firing, sent = False, len(ops.messages)
    wait_for(lambda: "approval_expired" in events(tmp_path))
    time.sleep(0.05)
    assert ops.calls == [] and len(ops.messages) == sent


def test_answered_ai_suggestion_does_not_also_expire(tmp_path):
    eng, ops = make(tmp_path, approval_ttl_seconds=0.3)
    ops.diagnosis = diag("restart-service", "api")
    eng.handle_alert(alert("DemoHighLatency", "frontend"))
    aid, token = approval_link(ops)
    assert eng.decide(aid, token, True) == "approved"
    wait_for(lambda: ops.calls)
    ops.firing = True                                   # even if the alert is still there at expiry time
    time.sleep(0.4)
    assert ops.calls == [("restart", "api")] and "approval_expired" not in events(tmp_path)


def test_click_after_expiry_still_runs_the_rules_fix(tmp_path):
    # The click can win the race against the timer; the fallback must not get lost.
    eng, ops = make(tmp_path, approval_ttl_seconds=60)
    ops.diagnosis = diag("restart-service", "api")
    eng.handle_alert(alert("DemoHighLatency", "frontend"))
    aid, token = approval_link(ops)
    eng.approvals[aid]["expires"] = 0
    assert eng.decide(aid, token, True) == "expired"
    wait_for(lambda: ops.calls)
    assert ops.calls == [("restart", "frontend")]


class PerServiceOps(FakeOps):
    """Each service has its own alert; restarting a service clears that one (plus whatever `also` says)."""
    def __init__(self, also=()):
        super().__init__()
        self.broken, self.also = {"api", "frontend"}, set(also)

    def alert_firing(self, alert, service):
        return service in self.broken

    def restart(self, service):
        self.calls.append(("restart", service))
        self.broken -= {service} | self.also


def suggest_api_for_frontend(tmp_path, ops):
    eng, _ = make(tmp_path, ops)
    ops.diagnosis = diag("restart-service", "api")      # AI blames api, rules.yaml says frontend
    assert eng.handle_alert(alert("DemoHighErrorRate", "frontend")) == "pending"
    return eng


def test_used_up_ai_suggestion_runs_the_rules_fix_early(tmp_path):
    # Regression (live test 2026-12-23): api was restarted for its own alert, the frontend kept waiting for a click.
    ops = PerServiceOps()
    eng = suggest_api_for_frontend(tmp_path, ops)
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "done"
    assert ops.calls == [("restart", "api"), ("restart", "frontend")]
    assert not eng.approvals and events(tmp_path).count("verified") == 2


def test_used_up_ai_suggestion_with_a_cleared_alert_restarts_nothing_else(tmp_path):
    ops = PerServiceOps(also=["frontend"])              # api was the real cause: the frontend recovers with it
    eng = suggest_api_for_frontend(tmp_path, ops)
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "done"
    assert ops.calls == [("restart", "api")] and "approval_expired" not in events(tmp_path)


def test_other_pending_approvals_are_not_ended_early(tmp_path):
    ops = PerServiceOps()
    eng = suggest_api_for_frontend(tmp_path, ops)
    ops.diagnosis = None
    eng.handle_alert(alert("DemoCrashLooping", "api"))  # high risk: only a human may answer this one
    (suggestion, crash) = eng.approvals
    eng.approvals[suggestion]["risk"] = "high"
    eng.handle_alert(alert("DemoHighErrorRate", "api"))
    assert ops.calls == [("restart", "api")] and set(eng.approvals) == {suggestion, crash}


def test_unanswered_normal_approval_is_logged_and_reported(tmp_path):
    # Regression (live test 2026-12-22): a crash-loop approval lapsed with no audit entry and no message.
    eng, ops = make(tmp_path, approval_ttl_seconds=0.1)
    eng.handle_alert(alert("DemoCrashLooping", "frontend"))
    wait_for(lambda: "nobody answered" in ops.messages[-1])
    assert ops.calls == [] and "approval_expired" in events(tmp_path)


def test_prometheus_down_blocks_and_reports(tmp_path):
    # Regression: the exception killed the alert's thread, so the alert vanished without a trace.
    eng, ops = make(tmp_path)
    ops.alert_firing = lambda *_: 1 / 0
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "blocked"
    assert ops.calls == [] and "Needs a human" in ops.messages[-1]


def test_prometheus_blip_during_verify_is_not_a_failure(tmp_path):
    eng, ops = make(tmp_path)
    answers = [True, RuntimeError("blip"), False, False]      # check, then three verify polls
    def flaky(*_):
        a = answers.pop(0) if answers else False
        if isinstance(a, Exception):
            raise a
        return a
    ops.alert_firing = flaky
    eng.handle_alert(alert("DemoHighErrorRate", "api"))
    assert events(tmp_path)[-1] == "verified"


def test_busy_service_does_not_call_a_human(tmp_path):
    eng, ops = make(tmp_path)
    eng.busy.add("api")
    assert eng.handle_alert(alert("DemoHighErrorRate", "api")) == "blocked"
    assert "human" not in ops.messages[-1]


def test_approvals_expire_before_alertmanager_resends():
    values = yaml.safe_load((Path(__file__).resolve().parents[3] / "platform/monitoring/values.yaml").read_text())
    repeat = values["alertmanager"]["config"]["route"]["repeat_interval"]
    ttl = inspect.signature(Engine).parameters["approval_ttl_seconds"].default
    assert repeat.endswith("m") and ttl + 120 <= int(repeat[:-1]) * 60     # room for the fix to clear the alert


def test_approved_but_blocked_ai_suggestion_runs_the_rules_fix(tmp_path):
    eng = suggest_api_for_frontend(tmp_path, ops := FakeOps())
    aid, token = approval_link(ops)
    eng.busy.add("api")
    assert eng.decide(aid, token, True).startswith("blocked")
    wait_for(lambda: "verified" in events(tmp_path))
    assert ops.calls == [("restart", "frontend")]


@pytest.mark.parametrize("firing", [True, False])
def test_approved_but_blocked_fix_calls_a_human_while_the_alert_fires(tmp_path, firing):
    eng, ops = make(tmp_path)
    eng.handle_alert(alert("DemoCrashLooping", "frontend"))
    aid, token = approval_link(ops)
    ops.in_progress, ops.firing, sent = False, firing, len(ops.messages)
    assert eng.decide(aid, token, True).startswith("blocked")
    if firing:
        wait_for(lambda: len(ops.messages) > sent)
        assert "no canary in progress" in ops.messages[-1] and "Needs a human" in ops.messages[-1]
    else:
        time.sleep(0.05)
        assert len(ops.messages) == sent
    assert ops.calls == []


def test_an_alert_without_a_service_is_reported(tmp_path):
    eng, ops = make(tmp_path)
    assert eng.handle_alert({"status": "firing", "labels": {"alertname": "DemoHighErrorRate"}}) == "blocked"
    assert ops.calls == [] and "Needs a human" in ops.messages[-1]
