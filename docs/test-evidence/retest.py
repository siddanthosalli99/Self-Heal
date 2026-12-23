"""Live retests of the bugs found on 2026-12-22/23, after the fixes were deployed. Same runners, new names.

    .venv/bin/python docs/test-evidence/retest.py
"""
import json
import time

import deploytest
import extras
import livetest as lt


def no_model():
    """Was 152 s and 178 s: each fix waited about 60 s for a model that could not be reached."""
    lt.k("apply", "-f", "-", stdin=extras.NETPOL)
    try:
        time.sleep(5)
        state = extras.py("remediation", "triage-agent", extras.REACH)
        lt.say("model blocked:", state)
        assert state.startswith("unreachable"), "the block does not work, test not valid"
        lt.run("latency", "retest-nomodel-latency")
        lt.run("stall", "retest-nomodel-stall")
    finally:
        lt.k("-n", "remediation", "delete", "networkpolicy", "livetest-block-model", "--ignore-not-found")
        time.sleep(5)
        lt.say("after unblock:", extras.py("remediation", "triage-agent", extras.REACH))


def three_faults(tag="retest-three-faults", cap=600):
    """The start of the storm test, without switching faults back on.
    The api used to stay broken when the AI blamed the busy worker."""
    lt.wait_ready()
    t0 = time.time()
    lt.say(f"=== {tag}")
    for service, fault in (("api", "errors"), ("frontend", "errors"), ("worker", "stall")):
        lt.call(service, "POST", f"/faults/{fault}?on=true")
    healed = None
    while time.time() - t0 < cap and healed is None:
        time.sleep(5)
        try:
            if not any(lt.switches().values()) and not lt.alerts():
                healed = round(time.time() - t0)
        except (RuntimeError, ValueError):
            pass                      # a pod is restarting
    log = lt.audit(t0)
    d = lt.HERE / "runs" / tag
    d.mkdir(parents=True, exist_ok=True)
    (d / "audit.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    lt.say(f"  {'PASS' if healed else 'FAIL'}: all faults gone and alerts clear after {healed} s; switches {lt.switches()}")
    for e in log:
        if e["event"] != "alert_received":
            why = (e.get("reason") or e.get("root_cause") or "")[:130]
            lt.say("   ", round(e["ts"] - t0), e["event"], e.get("alert"), e.get("runbook"), e.get("service"), why)
    if not healed:
        for service, fault in (("api", "errors"), ("frontend", "errors"), ("worker", "stall")):
            lt.call(service, "POST", f"/faults/{fault}?on=false")


if __name__ == "__main__":
    deploytest.main("crash", "retest-crash-unanswered", 900)    # was: the approval lapsed without a trace
    no_model()
    for f in ("errors", "memory_leak", "db_exhaustion"):
        lt.run(f, f"retest-{f}")
    three_faults()
