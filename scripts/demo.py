"""One real failure, repaired by the platform, shown live in the terminal. Needs only Python 3.9+ and kubectl.

    make demo     makes the api slow, then only watches: the alert, the decision, the fix and the check come from the cluster
    make check    only asks whether the platform is healthy and ready for a demo

Every line is read from the engine's audit log, from Prometheus, or from a probe that loads the shop's page once a second.
The fault is always switched off at the end, also after Ctrl+C or a failure.
"""
import argparse
import json
import signal
import subprocess
import sys
import threading
import time
from urllib.parse import quote

FAULT, SERVICE = "latency", "api"
CAP, COOLDOWN, SLOW = 600, 610, 1.0
MAX_USED = 4     # of the engine's 6 actions an hour: the demo needs one, two if the frontend is restarted too
PROM = "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy/api/v1"
TRAFFIC = 'sum(rate(http_requests_total{namespace="demo", service="api"}[1m])) > 0'
PODS = {"demo": ("frontend", "api", "worker", "postgres", "valkey", "loadgen"),
        "remediation": ("runbook-engine", "triage-agent"),
        "monitoring": ("prometheus-kube-prometheus-stack-prometheus-0", "alertmanager-kube-prometheus-stack-alertmanager-0")}
PROBE = """
import os, sys, threading, time, urllib.request
threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
while True:
    t = time.time()
    try:
        ok = urllib.request.urlopen("http://frontend:8000/", timeout=5).status == 200
    except Exception:
        ok = False
    print(t, int(ok), round(time.time() - t, 3), flush=True)
    time.sleep(max(0, 1 - (time.time() - t)))
"""
CTX = "kind-self-heal"


class Stopped(Exception):
    """Ctrl+C, a closed terminal or a cancelled job."""


def stop(signum, _frame):
    raise Stopped(signal.Signals(signum).name)


def kubectl(*args, tries=3):
    err = ""
    for i in range(tries):
        # Its own session: Ctrl+C reaches every process of the terminal, and must not kill the clean-up
        try:
            r = subprocess.run(["kubectl", "--context", CTX, *args], capture_output=True, text=True, timeout=30,
                               start_new_session=True, stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                return r.stdout
            err = r.stderr.strip()
        except subprocess.TimeoutExpired:
            err = "no answer in 30 s"
        if i < tries - 1:
            time.sleep(2)
    raise RuntimeError(f"kubectl {' '.join(args[:4])}: {err[-300:]}")


def pods(namespace):
    items = json.loads(kubectl("-n", namespace, "get", "pods", "-o", "json"))["items"]
    return [p for p in items if p["status"].get("phase") != "Succeeded" and not p["metadata"].get("deletionTimestamp")]


def is_ready(pod):
    states = pod["status"].get("containerStatuses", [])
    return bool(states) and all(c["ready"] for c in states)


def audit(since=0):
    """The engine's own log of every decision, from `since` on."""
    out = kubectl("-n", "remediation", "exec", "deploy/runbook-engine", "--",
                  "sh", "-c", "tail -n 300 /data/audit.jsonl 2>/dev/null || true")     # no file before the first alert
    events = []
    for line in out.splitlines():
        try:
            e = json.loads(line)
        except ValueError:      # half a line after a crash
            continue
        if e["ts"] >= since:
            events.append(e)
    return events


def prometheus(path):
    return json.loads(kubectl("get", "--raw", f"{PROM}/{path}"))["data"]


def alerts():
    return {f"{a['labels']['alertname']} on {a['labels'].get('service')}": a["state"]
            for a in prometheus("alerts")["alerts"] if a["labels"]["alertname"].startswith("Demo")}


def switch(on=None):
    """Set the fault in every api pod, or only read it. Returns the pods where it is on now, and the pod's clock."""
    method, path = ("GET", "/faults") if on is None else ("POST", f"/faults/{FAULT}?on={str(on).lower()}")
    code = ("import time, urllib.request as u; "
            f"r = u.Request('http://localhost:8000{path}', method='{method}'); "
            "print(time.time(), u.urlopen(r, timeout=20).read().decode())")
    active, clock = [], time.time()
    for name in [p["metadata"]["name"] for p in pods("demo") if p["metadata"].get("labels", {}).get("app") == SERVICE]:
        ts, answer = kubectl("-n", "demo", "exec", name, "--", "python", "-c", code).split(" ", 1)
        clock = float(ts)
        if any(json.loads(answer).values()):
            active.append(name)
    return active, clock


def engine_limits(log, now):
    """Why the engine would refuse to repair right now, or None. Its limits are waited out, never changed."""
    actions = [e for e in log if e["event"] == "action_started"]
    last = max((e["ts"] for e in actions if e.get("service") == SERVICE), default=0)
    if now - last < COOLDOWN:
        return (f"the engine restarted {SERVICE} a moment ago and waits 10 minutes before it does so again "
                f"({int(COOLDOWN - now + last)} s left)")
    used = sorted(e["ts"] for e in actions if now - e["ts"] < 3600)
    if len(used) > MAX_USED:
        left = int(used[len(used) - MAX_USED - 1] + 3600 - now)
        return f"the engine used {len(used)} of its 6 actions this hour ({left} s left)"
    return None


def not_ready():
    """What is still wrong, or None if a demo can start."""
    try:
        for namespace, names in PODS.items():
            found = pods(namespace)
            for name in names:
                mine = [p for p in found if name in (p["metadata"].get("labels", {}).get("app"), p["metadata"]["name"])]
                if not mine:
                    return f"{namespace}/{name} is not there yet"
                if not all(map(is_ready, mine)):
                    return f"{namespace}/{name} is starting"
        rules = {r["name"] for g in prometheus("rules?type=alert")["groups"] for r in g["rules"]}
        if "DemoHighLatency" not in rules:
            return "the alert rules are not loaded yet"
        if not prometheus(f"query?query={quote(TRAFFIC)}")["result"]:
            return "Prometheus has no traffic data of the api yet"
        if now := alerts():
            return "alerts are active: " + ", ".join(now)
        if on := switch()[0]:
            return f"a fault is already on in {on[0]} (this clears it: kubectl --context {CTX} -n demo delete pod {on[0]})"
        return engine_limits(audit(), time.time())
    except (RuntimeError, ValueError, KeyError) as exc:
        return str(exc)


def wait_ready(seconds):
    start, last = time.time(), None
    while why := not_ready():
        if time.time() - start >= seconds:
            sys.exit(f"Not ready: {why}")
        brief = why.split(" (")[0]
        if brief != last:
            print(f"  {time.time() - start:4.0f}s  waiting: {why}", flush=True)
            last = brief
        time.sleep(5)


def describe(e):
    """One audit event as (what, sentence), or None if it says nothing new."""
    service, event = e.get("service"), e["event"]
    if event == "triage":
        by = "fixed rules" if e["provider"] == "rules" else f"AI ({e['provider']})"
        why = "" if e["provider"] == "rules" else f": {e.get('root_cause')}"
        return "DECISION", f"{by}: {e['runbook']} on {service}{why}"
    if event == "alert_received" and e["status"] == "firing":
        return "ALERT", f"{e['alert']} on {service} reached the engine"
    return {
        "triage_failed": ("DECISION", "no diagnosis, so the fixed rules decide"),
        "waiting_for": ("DECISION", f"leave {service} alone: it is only slow because of {e.get('cause')}"),
        "action_started": ("FIX", f"{e.get('runbook')} on {service}"),
        "verified": ("VERIFIED", f"the alert on {service} stayed clear for 60 s"),
        "resolved": ("VERIFIED", f"{service} is fine again without a restart: {e.get('by')}"),
        "approval_requested": ("WAITING", f"the AI and the rules disagree, so {e.get('runbook')} on {service} waits for a human"),
        "blocked": ("BLOCKED", f"{e.get('runbook')} on {service}: {e.get('reason')}"),
        "verify_failed": ("FAILED", f"{e.get('runbook')} on {service} did not clear the alert"),
        "action_failed": ("FAILED", f"{e.get('runbook')} on {service}: {e.get('error')}"),
    }.get(event)


def usable_again(probes):
    """When the page became good again for good, or None. Before the first bad load there is nothing to recover from."""
    bad = [t for t, good, _ in probes if not good]
    return next((t for t, good, _ in probes if good and t > bad[-1]), None) if bad else None


class Screen:
    def __init__(self):
        self.t0 = time.time()
        self.live = sys.stdout.isatty()
        self.quiet_since = time.time()

    def clock(self, at=None):
        return f"+{(at or time.time()) - self.t0:.0f}s".rjust(5)

    def line(self, what, text, at=None):
        color = {"BREAK": 31, "ALERT": 33, "DECISION": 36, "FIX": 35, "VERIFIED": 32, "FAILED": 31, "BLOCKED": 33}.get(what, 0)
        label = f"\033[1;{color}m{what:<9}\033[0m" if self.live else f"{what:<9}"
        clear = "\r\033[K" if self.live else ""
        print(f"{clear}  {self.clock(at)}  {label} {text}", flush=True)
        self.quiet_since = time.time()

    def waiting(self, text):
        """A clock that moves in a terminal, and a line now and then in a log file."""
        if self.live:
            print(f"\r\033[K  {self.clock()}  \033[2m{text}\033[0m", end="", flush=True)
        elif time.time() - self.quiet_since > 20:
            self.line("...", text)


def switch_off():
    """Whatever happened before: leave no fault behind. If the pod doesn't answer, replace it, which clears it too."""
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, signal.SIG_IGN)
    try:
        switch(on=False)
        if not switch()[0]:
            print("Fault switch: off (checked).", flush=True)
            return
    except (RuntimeError, ValueError):
        pass
    try:
        kubectl("-n", "demo", "delete", "pod", "-l", f"app={SERVICE}", "--wait=false")
        print(f"Fault switch: {SERVICE} didn't answer, so its pod was replaced. That clears the fault.", flush=True)
    except RuntimeError as exc:
        print(f"COULD NOT switch the fault off: {exc}\n"
              f"Do it by hand: kubectl --context {CTX} -n demo delete pod -l app={SERVICE}", flush=True)


def demo():
    print("Self-Heal demo: one real failure, repaired without a human\n", flush=True)
    wait_ready(0)
    print("  Platform healthy: shop, monitoring and engine are up, no alert is active.", flush=True)
    probe = subprocess.Popen(["kubectl", "--context", CTX, "-n", "demo", "exec", "-i", "deploy/loadgen", "--",
                              "python", "-u", "-c", PROBE], text=True, start_new_session=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    probes = []            # (when, good, seconds)

    def read():
        for row in probe.stdout:
            t, ok, took = row.split()
            probes.append((float(t), ok == "1" and float(took) < SLOW, float(took)))
    threading.Thread(target=read, daemon=True).start()

    try:
        time.sleep(8)
        before = sorted(took for _, good, took in probes if good)
        if len(before) < 4 or len(before) < len(probes) - 1:
            sys.exit("The shop's page is not healthy to begin with, so nothing was broken.")
        print(f"  The shop's page loads in {before[len(before) // 2]:.2f} s.\n", flush=True)
        screen = Screen()
        _, clock = switch(on=True)       # the audit log has the cluster's clock, this machine may have another one
        ahead = clock - time.time()
        screen.line("BREAK", f"the {SERVICE} gets 2 s slower on every request (fault switch `{FAULT}`)")
        ok = watch(screen, probes, screen.t0 + ahead, ahead, probe)
    finally:
        switch_off()
        probe.terminate()
    sys.exit(0 if ok else 1)


def watch(screen, probes, t0, ahead, probe):
    """Print what the platform does. True once the api's fix is verified and the page is fast."""
    seen, firing, times, slow_told, fast_told = 0, set(), {}, False, False
    while time.time() - screen.t0 < CAP:
        if probe.poll() is not None:
            print("\nThe page probe stopped, so this run proves nothing.")
            return False
        try:
            log, active = audit(t0), alerts()
        except RuntimeError as exc:
            screen.waiting(f"the cluster didn't answer, trying again ({str(exc)[:80]})")
            continue
        for e in log[seen:]:
            if line := describe(e):
                screen.line(*line, at=e["ts"] - ahead)
            if e.get("service") == SERVICE:
                times.setdefault(e["event"], e["ts"] - ahead - screen.t0)
        seen = len(log)
        firing |= {a for a, state in active.items() if state == "firing"}
        mine = [p for p in list(probes) if p[0] >= t0]
        fast_at = usable_again(mine)
        if not slow_told and any(not good for _, good, _ in mine):
            slow_told = True
            took = next(took for _, good, took in mine if not good)
            shop = [p for p in pods("demo") if p["metadata"].get("labels", {}).get("app") in ("frontend", "api")]
            health = "Kubernetes still calls every pod healthy" if all(map(is_ready, shop)) else "a pod is not ready"
            screen.line("USERS", f"feel it: the page takes {took:.1f} s, and {health}")
        # Fast for 5 s in a row and the api was restarted: now it counts as repaired for the users
        if not fast_told and "action_done" in times and fast_at and mine[-1][0] - fast_at >= 5:
            fast_told = True
            screen.line("USERS", f"the page is fast again: {mine[-1][2]:.2f} s", at=fast_at - ahead)
        if any(e["event"] in ("verify_failed", "action_failed") and e.get("service") == SERVICE for e in log):
            print("\nNOT REPAIRED: the engine's fix did not work. See: make audit")
            return False
        if "verified" in times and fast_told:
            fast = fast_at - ahead - screen.t0
            clicks = sum(e["event"] in ("approved", "rejected") for e in log)
            print(f"\nRepaired. Fault to alert: {times['alert_received']:.0f} s. Fault to usable page: {fast:.0f} s. "
                  f"Fault to verified fix: {times['verified']:.0f} s.\n"
                  f"Total time: {time.time() - screen.t0:.0f} s, {clicks} human clicks.")
            return True
        page = f"page: {mine[-1][2]:.2f} s" if mine else "page: ..."
        now = "checking that the alert stays away" if "action_done" in times else \
            "alert seen, waiting for the engine" if firing else \
            "Prometheus sees it and waits a minute to be sure" if active else "waiting for Prometheus to notice"
        screen.waiting(f"{page}   {now}")
        time.sleep(1)
    print(f"\nNOT REPAIRED after {CAP} s. See: make audit")
    return False


def main():
    global CTX
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--context", default=CTX)
    p.add_argument("--check", action="store_true", help="only check that a demo can start")
    p.add_argument("--wait", type=int, default=0, help="with --check: seconds to wait until it can")
    args = p.parse_args()
    CTX = args.context
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, stop)
    try:
        if args.check:
            wait_ready(args.wait)
            print("Platform healthy: shop, monitoring and engine are up, no alert is active.")
        else:
            demo()
    except Stopped as exc:
        sys.exit(f"Stopped ({exc}).")


if __name__ == "__main__":
    main()
