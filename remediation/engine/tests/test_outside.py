"""Services outside the demo: opt-in, levels, causes and limits, against a fake cluster."""

import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "engine"), str(Path(__file__).parent)]
import protect  # noqa: E402
from test_engine import FakeOps  # noqa: E402

from engine import Engine, load_runbooks  # noqa: E402

RUNBOOKS, RULES = load_runbooks(ROOT / "runbooks")
ORDERS, INVOICES, EMAILS = "svc-orders/orders", "svc-invoices/invoices", "svc-emails/emails"


class Cluster(FakeOps):
    """`alerts` is what Prometheus says: {service: {alert: store or None}}. A restart clears the service's own alerts."""

    def __init__(self, **levels):
        super().__init__()
        self.alerts, self.cures, self.in_progress = {}, True, False
        self.meta = {
            ORDERS: self.enrol("auto"),
            INVOICES: self.enrol("auto", **{"depends-on": "orders"}),
            EMAILS: self.enrol("auto", kind="worker"),
        }

    @staticmethod
    def enrol(level, kind="api", enabled="true", **notes):
        p = protect.PREFIX
        return (
            {f"{p}/enabled": enabled, f"{p}/kind": kind},
            {f"{p}/level": level, f"{p}/max-replicas": "3", **{f"{p}/{key}": value for key, value in notes.items()}},
        )

    def settings(self, service):
        return protect.read(*self.meta[service]) if service in self.meta else None

    def troubles(self, service):
        return sorted(self.alerts.get(service, {}).items())

    def alert_firing(self, alert, service):
        return alert in self.alerts.get(service, {})

    def restart(self, service):
        self.calls.append(("restart", service))
        if self.cures:
            self.alerts.pop(service, None)

    def requeue_stuck(self, service):
        self.calls.append(("requeue", service))
        return 1


@pytest.fixture
def world(tmp_path):
    ops = Cluster()
    quick = dict(
        settle_seconds=0, poll_seconds=0.005, clear_seconds=0.02, look_twice_seconds=0.02, wait_for_dependency_seconds=0.3
    )
    ops.engine = lambda **kw: Engine(RUNBOOKS, RULES, ops, tmp_path / "audit.jsonl", **quick | kw)
    ops.audit = tmp_path / "audit.jsonl"
    return ops


def fire(ops, eng, service, alert="ServiceHighErrorRate", store=None):
    ops.alerts.setdefault(service, {})[alert] = store
    namespace, name = service.split("/")
    return eng.handle_alert({"status": "firing", "labels": {"alertname": alert, "service": name, "namespace": namespace}})


def events(ops):
    return [json.loads(line) for line in ops.audit.read_text().splitlines()]


# ---- opting in and levels ----
def test_auto_repairs_and_checks(world):
    assert fire(world, world.engine(), ORDERS) == "done"
    assert world.calls == [("restart", ORDERS)] and "verified" in [e["event"] for e in events(world)]


def test_a_stuck_worker_gets_its_job_back_first(world):
    fire(world, world.engine(), EMAILS, "ServiceQueueStuck")
    assert world.calls == [("requeue", EMAILS), ("restart", EMAILS)]


@pytest.mark.parametrize("meta", [({}, {}), None, Cluster.enrol("auto", enabled="false"), Cluster.enrol("auto", enabled="True")])
def test_not_opted_in_is_never_touched(world, meta):
    if meta is None:
        del world.meta[ORDERS]
    else:
        world.meta[ORDERS] = meta
    assert fire(world, world.engine(), ORDERS) == "not_opted_in"
    assert world.calls == [] and world.messages == []


@pytest.mark.parametrize(
    "meta",
    [
        Cluster.enrol("watch"),
        Cluster.enrol(""),
        Cluster.enrol("AUTO"),
        Cluster.enrol("auto; rm"),
        Cluster.enrol("auto", **{"max-replicas": "many"}),
        Cluster.enrol("auto", **{"max-replicas": "-1"}),
    ],
)
def test_watch_and_anything_strange_only_explains(world, meta):
    world.meta[ORDERS] = meta
    assert fire(world, world.engine(), ORDERS) == "left_alone"
    assert world.calls == [] and "restart-service" in world.messages[0]


def test_settings_that_cannot_be_read_mean_watch(world):
    world.settings = lambda service: 1 / 0
    assert fire(world, world.engine(), ORDERS) == "left_alone" and world.calls == []


def test_ask_waits_for_a_click(world):
    world.meta[ORDERS] = Cluster.enrol("ask")
    eng = world.engine()
    assert fire(world, eng, ORDERS) == "pending" and world.calls == []
    ((aid, request),) = eng.approvals.items()
    assert eng.decide(aid, request["token"], True) == "approved"
    wait(lambda: world.calls == [("restart", ORDERS)])


def test_protection_turned_down_while_the_approval_waits(world):
    world.meta[ORDERS] = Cluster.enrol("ask")
    eng = world.engine()
    fire(world, eng, ORDERS)
    ((aid, request),) = eng.approvals.items()
    world.meta[ORDERS] = Cluster.enrol("watch")
    assert "on watch" in eng.decide(aid, request["token"], True) and world.calls == []


@pytest.mark.parametrize("now", ["watch", "ask", None])
def test_the_level_is_read_again_right_before_acting(world, now):
    eng, real = world.engine(), None
    real = eng.audit

    def turned_down(event, **fields):  # between the checks and the action
        if event == "action_started":
            world.meta[ORDERS] = Cluster.enrol(now) if now else ({}, {})
        real(event, **fields)

    eng.audit = turned_down
    fire(world, eng, ORDERS)
    assert (
        world.calls == [] and "stopped" in [e["event"] for e in events(world)] and "stopped before acting" in world.messages[-1]
    )


def test_only_the_runbooks_it_allows(world):
    world.meta[ORDERS] = Cluster.enrol("auto", runbooks="scale-up")
    assert fire(world, world.engine(), ORDERS) == "blocked" and world.calls == []


def test_a_runbook_must_fit_the_kind(world):
    assert fire(world, world.engine(), ORDERS, "ServiceQueueStuck") == "blocked" and world.calls == []


# ---- what is really broken ----
def test_a_healthy_caller_is_left_alone_while_its_dependency_is_broken(world):
    eng = world.engine()
    world.alerts[ORDERS] = {"ServiceHighErrorRate": None}
    thread = threading.Thread(target=fire, args=(world, eng, INVOICES))
    thread.start()
    time.sleep(0.05)
    assert world.calls == []
    world.alerts.clear()  # orders was repaired, and invoices with it
    thread.join(2)
    assert world.calls == [] and "resolved" in [e["event"] for e in events(world)]


def test_the_dependencys_alert_may_come_a_little_later(world):
    eng = world.engine(look_twice_seconds=0.1)
    threading.Timer(0.04, lambda: world.alerts.update({ORDERS: {"ServiceHighErrorRate": None}})).start()
    fire(world, eng, INVOICES)
    assert ("restart", INVOICES) not in world.calls


def test_a_caller_with_its_own_problem_is_repaired(world):
    assert fire(world, world.engine(), INVOICES, "ServiceHighLatency") == "done"
    assert world.calls == [("restart", INVOICES)]


def test_a_caller_that_stays_broken_after_its_dependency_works_again(world):
    eng = world.engine()
    world.alerts[ORDERS] = {"ServiceHighErrorRate": None}
    threading.Timer(0.05, lambda: world.alerts.pop(ORDERS)).start()
    assert fire(world, eng, INVOICES) == "done" and world.calls == [("restart", INVOICES)]


def test_a_dependency_that_did_not_opt_in_is_named_not_touched(world):
    world.meta[ORDERS] = ({}, {})
    world.alerts[ORDERS] = {"ServiceDown": None}
    assert fire(world, world.engine(), INVOICES) == "left_alone"
    assert world.calls == [] and ORDERS in world.messages[-1]


def test_waiting_for_a_dependency_ends(world):
    world.alerts[ORDERS] = {"ServiceDown": None}
    assert fire(world, world.engine(), INVOICES) == "left_alone" and "still broken" in world.messages[-1] and world.calls == []


@pytest.mark.parametrize("service", [ORDERS, INVOICES])
def test_a_store_that_is_down_is_the_cause(world, service):
    world.alerts[ORDERS] = {"ServiceStoreDown": "postgres"}
    assert fire(world, world.engine(), service) == "left_alone"
    assert world.calls == [] and "postgres" in world.messages[-1]


def test_circles_and_the_budget_alert_do_not_confuse_it(world):
    world.meta[ORDERS] = Cluster.enrol("auto", **{"depends-on": "invoices"})
    world.alerts[INVOICES] = {protect.BUDGET: None}
    assert fire(world, world.engine(), ORDERS) == "done"
    world.alerts[ORDERS] = world.alerts[INVOICES] = {"ServiceHighErrorRate": None}
    assert protect.find_cause(ORDERS, world.settings, world.troubles) == ("dependency", INVOICES)


@pytest.mark.parametrize(
    "alert, new, words",
    [
        ("ServiceCrashLooping", True, "new version"),
        ("ServiceCrashLooping", False, "restarts it"),
        ("ServiceOutOfMemory", False, "already restarted"),
        ("ServiceDown", False, "no runbook"),
    ],
)
def test_alerts_where_a_restart_cannot_help(world, alert, new, words):
    world.in_progress = new
    assert fire(world, world.engine(), ORDERS, alert) == "left_alone"
    assert world.calls == [] and words in world.messages[-1]


def test_a_new_version_on_trial_is_not_disturbed(world):
    world.in_progress = True  # errors come from the new version
    eng = world.engine()

    def stopped():  # Argo Rollouts goes back by itself
        world.in_progress = False
        world.alerts.clear()

    threading.Timer(0.05, stopped).start()
    assert fire(world, eng, ORDERS) == "resolved" and world.calls == []


def test_a_fault_that_outlives_the_trial_is_repaired(world):
    world.in_progress = True
    threading.Timer(0.05, lambda: setattr(world, "in_progress", False)).start()
    assert fire(world, world.engine(), ORDERS) == "done" and world.calls == [("restart", ORDERS)]


def test_a_trial_that_never_ends_is_reported(world):
    world.in_progress = True
    assert fire(world, world.engine(), ORDERS) == "left_alone" and "not over" in world.messages[-1] and world.calls == []


def test_two_alerts_of_one_service_are_one_repair(world):
    eng = world.engine(settle_seconds=0.1)
    first = threading.Thread(target=fire, args=(world, eng, ORDERS))
    world.alerts[ORDERS] = {"ServiceHighLatency": None}
    first.start()
    wait(lambda: eng.busy)
    world.alerts[ORDERS] = {"ServiceHighLatency": None}
    threading.Timer(0.03, world.alerts.clear).start()
    second = eng.handle_alert(
        {"status": "firing", "labels": {"alertname": "ServiceHighLatency", "service": "orders", "namespace": "svc-orders"}}
    )
    first.join(2)
    assert second == "resolved" and world.calls == [("restart", ORDERS)] and world.messages[-1].startswith(":white_check_mark:")


# ---- limits ----
def test_a_fix_that_did_not_help_is_not_repeated_even_after_a_restart_of_the_engine(world):
    world.cures = False
    book = RUNBOOKS["restart-service"]
    quick = {
        **RUNBOOKS,
        "restart-service": type(book)(**{**book.__dict__, "cooldown_minutes": 0, "verify_timeout_seconds": 0.05}),
    }
    eng = world.engine()
    eng.runbooks = quick
    fire(world, eng, ORDERS)
    again = world.engine()
    again.runbooks = quick
    assert fire(world, again, ORDERS) == "blocked" and "didn't help" in world.messages[-1]
    assert world.calls == [("restart", ORDERS)]


def test_limit_for_one_service(world):
    eng = world.engine(max_per_service=1)
    eng.history.append((time.time() - 1200, "restart-service", ORDERS))
    assert fire(world, eng, ORDERS) == "blocked" and "limit for one service" in world.messages[-1]
    world.alerts.clear()
    assert fire(world, eng, INVOICES) == "done"


def test_the_same_name_in_two_namespaces_is_two_services(world):
    world.meta["shop/orders"] = Cluster.enrol("auto")
    eng = world.engine()
    fire(world, eng, ORDERS)
    assert fire(world, eng, "shop/orders") == "done" and world.calls == [("restart", ORDERS), ("restart", "shop/orders")]


@pytest.mark.parametrize(
    "namespace, service, alert",
    [
        ('x"} or vector(1)', "a", "ServiceDown"),
        ("svc-a", 'a"}', "ServiceDown"),
        ("svc-a", None, "ServiceDown"),
        ("svc-a", "a", "Service.*"),
        ("svc-a", "a", "Watchdog"),
    ],
)
def test_strange_labels_never_reach_a_query(world, namespace, service, alert):
    world.settings = world.troubles = world.alert_firing = lambda *a: pytest.fail("asked with a strange name")
    eng = world.engine()
    assert (
        eng.handle_alert({"status": "firing", "labels": {"alertname": alert, "service": service, "namespace": namespace}})
        == "blocked"
    )


# ---- the engine itself ----
def test_an_approval_lost_in_a_restart_is_reported_once(world):
    world.meta[ORDERS] = Cluster.enrol("ask")
    fire(world, world.engine(), ORDERS)
    world.messages.clear()
    world.engine()
    assert "restarted" in world.messages[-1]
    world.messages.clear()
    world.engine()
    assert world.messages == []


def test_a_half_written_line_does_not_stop_the_engine(world):
    fire(world, world.engine(), ORDERS)
    with world.audit.open("a") as f:
        f.write('{"ts": 1, "eve')
    assert len(world.engine().history) == 1


def test_without_the_demo_its_namespace_is_like_any_other(world):
    eng = world.engine(demo=False)
    assert eng.handle_alert({"status": "firing", "labels": {"alertname": "DemoHighErrorRate", "service": "api"}}) == "blocked"
    assert fire(world, eng, "demo/api") == "not_opted_in" and world.calls == []


def wait(true, seconds=2):
    end = time.time() + seconds
    while not true():
        assert time.time() < end
        time.sleep(0.01)


# ---- the AI's advice ----
def advice(runbook, service, **more):
    return {"runbook": runbook, "service": service, "provider": "x", "confidence": 0.9, "summary": "s", "root_cause": "c", **more}


def test_without_permission_the_ai_is_never_asked(world):
    world.triage = lambda request: pytest.fail("asked the AI")
    assert fire(world, world.engine(), ORDERS) == "done"


def test_advice_that_agrees_changes_nothing_about_the_rules(world):
    world.meta[ORDERS] = Cluster.enrol("auto", ai="true")
    world.diagnosis = advice("restart-service", ORDERS)
    assert fire(world, world.engine(), ORDERS) == "done" and world.calls == [("restart", ORDERS)]


def test_other_advice_waits_for_a_human_and_then_the_rules_decide(world):
    world.meta[ORDERS] = Cluster.enrol("auto", ai="true")
    world.diagnosis = advice("scale-up", ORDERS)
    eng = world.engine(approval_ttl_seconds=0.05)
    assert fire(world, eng, ORDERS) == "pending" and world.calls == []
    wait(lambda: world.calls == [("restart", ORDERS)])


def test_advice_never_gets_past_watch_or_opt_in(world):
    world.meta[ORDERS] = Cluster.enrol("watch", ai="true")
    world.diagnosis = advice("scale-up", ORDERS)
    assert fire(world, world.engine(), ORDERS) == "left_alone"
    world.meta[ORDERS] = Cluster.enrol("auto", ai="true")
    world.diagnosis = advice("restart-service", EMAILS)  # another service altogether, not opted in
    del world.meta[EMAILS]
    fire(world, world.engine(), ORDERS)
    assert ("restart", EMAILS) not in world.calls


@pytest.mark.parametrize("answer", [None, {"runbook": 1}, RuntimeError("down"), advice("none", "")])
def test_no_or_broken_advice_leaves_it_to_the_rules(world, answer):
    world.meta[ORDERS] = Cluster.enrol("auto", ai="true")
    world.diagnosis = answer
    assert fire(world, world.engine(), ORDERS) == "done"


# ---- the demo itself: the same search for the cause ----
def demo(ops, eng, service, alert="DemoHighErrorRate"):
    ops.alerts.setdefault(service, {})[alert] = None
    return eng.handle_alert({"status": "firing", "labels": {"alertname": alert, "service": service}})


def test_the_demos_healthy_frontend_is_left_alone_while_the_api_is_broken(world):
    # Regression (live test 2026-12-24): the AI said "none", and the rules restarted both.
    world.diagnosis = advice("none", "")
    eng, results = world.engine(), []
    world.alerts = {"api": {"DemoHighErrorRate": None}, "frontend": {"DemoHighErrorRate": None}}
    waiting = threading.Thread(target=lambda: results.append(demo(world, eng, "frontend")))
    waiting.start()
    wait(lambda: world.audit.exists() and "waiting_for" in [e["event"] for e in events(world)])
    world.alerts.pop("frontend")                        # it recovers together with the api
    assert demo(world, eng, "api") == "done"
    waiting.join(2)
    assert results == ["resolved"] and world.calls == [("restart", "api")]


def test_the_demos_api_alert_may_come_a_little_later(world):
    threading.Timer(0.005, lambda: world.alerts.update(api={"DemoHighLatency": None})).start()
    assert demo(world, world.engine(), "frontend", "DemoHighLatency") == "left_alone" and world.calls == []


def test_the_demos_frontend_with_its_own_problem_is_repaired(world):
    assert demo(world, world.engine(), "frontend") == "done"
    assert world.calls == [("restart", "frontend")]


def test_the_demos_frontend_that_stays_broken_after_the_api_works_again(world):
    world.alerts = {"api": {"DemoHighErrorRate": None}}
    threading.Timer(0.05, lambda: world.alerts.pop("api")).start()
    assert demo(world, world.engine(), "frontend") == "done"
    assert world.calls == [("restart", "frontend")]


def test_the_event_after_a_half_written_line_is_kept(world):
    world.audit.write_text('{"ts": 1, "eve')
    fire(world, world.engine(), ORDERS)
    assert len(world.engine().history) == 1  # so the cooldown also holds after the next restart
