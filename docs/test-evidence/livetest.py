"""Live fault-test runner used for docs/live-test-report.md. Local kind cluster only.

    .venv/bin/python docs/test-evidence/livetest.py control
    .venv/bin/python docs/test-evidence/livetest.py round 1            # one run of each runtime fault
    .venv/bin/python docs/test-evidence/livetest.py one latency tag    # a single run

It only flips the app's own fault switch and watches. It never fixes anything during a run; if the app
is not healthy after 10 minutes the run is a FAIL and only then is the fault reset.
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
CTX = "kind-self-heal"
CAP, STABLE, SLOW = 600, 60, 1.0
MAX_USED = int(os.getenv("MAX_USED", "3"))   # start a run only if the engine used at most this many of its 6 hourly actions
PROM = "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy/api/v1"
FAULTS = {  # fault -> (service it is switched on in, alert that must fire, that alert's service label)
    "memory_leak": ("api", "DemoContainerOOMKilled", "api"),
    "latency": ("api", "DemoHighLatency", "api"),
    "errors": ("api", "DemoHighErrorRate", "api"),
    "db_exhaustion": ("api", "DemoDBConnectionsExhausted", "postgres"),
    "stall": ("worker", "DemoWorkerQueueBacklog", "worker"),
}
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


def say(*a):
    print(f"{datetime.now():%H:%M:%S}", *a, flush=True)


def k(*args, stdin=None, tries=3):
    for i in range(tries):
        r = subprocess.run(["kubectl", "--context", CTX, *args], input=stdin, capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return r.stdout
        time.sleep(2)
    raise RuntimeError(f"kubectl {args[:4]}: {r.stderr[:300]}")


def alerts():
    r = json.loads(k("get", "--raw", f"{PROM}/alerts"))
    return {f"{a['labels']['alertname']}/{a['labels'].get('service')}": a["state"]
            for a in r["data"]["alerts"] if a["labels"]["alertname"].startswith("Demo")}


def audit(since=0):
    out = k("-n", "remediation", "exec", "deploy/runbook-engine", "--", "cat", "/data/audit.jsonl")
    return [e for e in map(json.loads, filter(None, out.splitlines())) if e["ts"] >= since]


def pods(app=None):
    items = json.loads(k("-n", "demo", "get", "pods", "-o", "json"))["items"]
    return [p for p in items if p["status"]["phase"] != "Succeeded" and not p["metadata"].get("deletionTimestamp")
            and (app is None or p["metadata"].get("labels", {}).get("app") == app)]


def call(service, method, path):
    pod = max(pods(service), key=lambda p: p["metadata"]["creationTimestamp"])["metadata"]["name"]
    code = ("import urllib.request as u;"
            f"print(u.urlopen(u.Request('http://localhost:8000{path}',method='{method}'),timeout=20).read().decode())")
    return pod, json.loads(k("-n", "demo", "exec", pod, "--", "python", "-c", code))


def switches():
    return {s: [f for f, on in call(s, "GET", "/faults")[1].items() if on] for s in ("frontend", "api", "worker")}


def queue():
    out = k("-n", "demo", "exec", "deploy/valkey", "--", "sh", "-c", "valkey-cli llen jobs; valkey-cli llen processing")
    return [int(x.split()[-1]) for x in out.splitlines()]


def not_ready():
    """Why a run can't start yet, or None. Waits out the engine's own limits instead of changing them."""
    now, log = time.time(), audit(time.time() - 7200)
    acts = [e["ts"] for e in log if e["event"] == "action_started"]
    closed = {e.get("approval") for e in log if e["event"] in ("approved", "rejected", "approval_expired")}
    if a := alerts():
        return f"alerts {a}"
    if any(not all(c["ready"] for c in p["status"].get("containerStatuses", [{"ready": False}])) for p in pods()):
        return "pods not ready"
    if acts and now - max(acts) < 610:
        return "cooldown from the previous run"
    if sum(now - t < 3600 for t in acts) > MAX_USED:
        return f"rate limit: more than {MAX_USED} of 6 actions used this hour"
    if any(e["event"] == "approval_requested" and e["approval"] not in closed and now < e["expires"] + 10 for e in log):
        return "an old approval is still open"
    if any(s := switches().values()):
        return f"fault switches still on {list(s)}"
    return None


def wait_ready(timeout=5400):
    end, last = time.time() + timeout, None
    while why := not_ready():
        if why != last:
            say("waiting:", why)
        last = why
        if time.time() > end:
            sys.exit(f"cluster never became ready for the next run: {why}")
        time.sleep(15)


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def amtool(*args):
    return k("-n", "monitoring", "exec", "alertmanager-kube-prometheus-stack-alertmanager-0", "-c", "alertmanager", "--",
             "amtool", "--alertmanager.url=http://localhost:9093", "silence", *args).strip()


def silence(minutes):
    return amtool("add", 'alertname=~"Demo.*"', f"--duration={minutes}m", "--author=livetest.py", "--comment=control test: healing off")


class Watch:
    """Samples user probe, alerts, queue and pods from before the fault until stop()."""

    def __init__(self):
        self.probes, self.samples = [], []
        self.p = subprocess.Popen(["kubectl", "--context", CTX, "-n", "demo", "exec", "-i", "deploy/loadgen", "--",
                                   "python", "-u", "-c", PROBE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            t, ok, took = line.split()
            self.probes.append((float(t), ok == "1" and float(took) < SLOW, float(took)))

    def sample(self):
        s = {"t": time.time(), "alerts": alerts(), "queue": queue(),
             "pods": {p["metadata"]["name"]: [[c["ready"], c["restartCount"]] for c in p["status"].get("containerStatuses", [])]
                      for p in pods() if p["metadata"]["labels"].get("app") in ("frontend", "api", "worker", "postgres")}}
        self.samples.append(s)
        return s

    def health(self, t0, fault):
        """(first bad, recovered) in seconds after t0; recovered needs STABLE good seconds after the last bad one."""
        seq = [(s["t"], s["queue"][0] <= 5) for s in self.samples] if fault == "stall" else [(t, ok) for t, ok, _ in self.probes]
        seq = [x for x in seq if x[0] >= t0]
        bad = [t for t, ok in seq if not ok]
        if not bad:
            return None, None
        after = [t for t, _ in seq if t > bad[-1]]
        ok = after and seq[-1][0] - after[0] >= STABLE and time.time() - seq[-1][0] < 30
        return round(bad[0] - t0, 1), round(after[0] - t0, 1) if ok else None

    def stop(self):
        self.p.terminate()


def follow(w, t0, fault, cap, fired, cleared):
    """Watch until recovered and quiet, or until cap."""
    want = f"{FAULTS[fault][1]}/{FAULTS[fault][2]}"
    while time.time() - t0 < cap:
        try:
            now = w.sample()
        except (RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
            say("  sample failed, retrying:", str(exc)[:120])
            time.sleep(3)
            continue
        el = round(now["t"] - t0)
        for a, st in now["alerts"].items():
            if st == "firing" and a not in fired:
                fired[a] = el
                say(f"  +{el}s FIRING {a}")
        for a in fired:
            if a in now["alerts"]:
                cleared.pop(a, None)
            elif a not in cleared:
                cleared[a] = el
                say(f"  +{el}s cleared {a}")
        if w.p.poll() is not None:
            raise SystemExit("the user probe died: run is not valid")
        if want in fired and not now["alerts"] and w.health(t0, fault)[1] is not None:
            log = audit(t0)
            open_ = sum(e["event"] == "action_started" for e in log) - sum(
                e["event"] in ("verified", "verify_failed", "action_failed", "dry_run") for e in log)
            if open_ <= 0:
                return True
        time.sleep(4)
    return False


def run(fault, tag, control=False):
    service, alert, alert_service = FAULTS[fault]
    say(f"=== {tag}: {fault} on {service}")
    wait_ready()
    w, sid = Watch(), None
    fired, cleared, extra = {}, {}, {}
    try:
        time.sleep(20)
        w.sample()
        if len(w.probes) < 10 or sum(not ok for _, ok, _ in w.probes) > 1:
            raise SystemExit("baseline not healthy")
        if control:
            sid = silence(30)
            say("  healing OFF: Alertmanager silence", sid)
        t0 = time.time()
        pod, _ = call(service, "POST", f"/faults/{fault}?on=true")
        say(f"  fault ON in {pod} at {iso(t0)}")
        done = follow(w, t0, fault, CAP, fired, cleared)
        bad, rec = w.health(t0, fault)
        if control:
            on = switches()
            extra = {"healing_off": {"broken_after_s": round(time.time() - t0), "recovered_s": rec, "alerts_fired": dict(fired),
                                     "switches_after": on, "engine_events": [e["event"] for e in audit(t0)],
                                     "bad_probes": sum(not ok for t, ok, _ in w.probes if t >= t0),
                                     "probes": sum(t >= t0 for t, _, _ in w.probes)}}
            say("  healing-off result:", json.dumps(extra["healing_off"]))
            amtool("expire", sid)
            sid, t1 = None, time.time()
            say("  healing back ON; fault left on, not touched")
            done = follow(w, t1, fault, CAP, {}, {})
            extra["healing_on"] = {"at_s": round(t1 - t0), "recovered_s_after_on": w.health(t1, fault)[1]}
            bad, rec = w.health(t0, fault)
        try:
            on = switches()
        except RuntimeError as exc:
            on = {"error": str(exc)[:200]}
        log = audit(t0)
        res = {"tag": tag, "fault": fault, "service": service, "fault_on": iso(t0), "pod": pod,
               "expected_alert": f"{alert}/{alert_service}", "time_to_alert_s": fired.get(f"{alert}/{alert_service}"),
               "first_alert_s": min(fired.values(), default=None), "alerts_fired_s": fired, "alerts_cleared_s": cleared,
               "user_impact_from_s": bad, "recovered_s": rec, "quiet_and_verified": done, "switches_after": on,
               "human_clicks": sum(e["event"] in ("approved", "rejected") for e in log),
               "max_queue": max(s["queue"][0] for s in w.samples),
               "engine": [{"s": round(e["ts"] - t0, 1), **{x: e[x] for x in e if x != "ts"}} for e in log], **extra}
        res["result"] = "PASS" if (rec is not None and res["time_to_alert_s"] is not None and not any(on.values())
                                   and (control or rec <= CAP)) else "FAIL"
        d = HERE / "runs" / tag
        d.mkdir(parents=True, exist_ok=True)
        (d / "result.json").write_text(json.dumps(res, indent=1) + "\n")
        (d / "audit.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
        (d / "samples.jsonl").write_text("".join(json.dumps(s) + "\n" for s in w.samples))
        (d / "probe.csv").write_text("unix_ts,ok_under_1s,seconds\n" + "".join(f"{t:.2f},{int(o)},{s}\n" for t, o, s in w.probes))
        (d / "pod-events.txt").write_text(k("-n", "demo", "get", "events", "--sort-by=.lastTimestamp", "-o",
                                            "custom-columns=LAST:.lastTimestamp,EVENTTIME:.eventTime,TYPE:.type,REASON:.reason,"
                                            "OBJ:.involvedObject.name,COUNT:.count,MSG:.message"))
        with (HERE / "results.jsonl").open("a") as f:
            f.write(json.dumps(res) + "\n")
        say(f"  {res['result']}: alert +{res['time_to_alert_s']}s, recovered +{rec}s, switches {on}")
        for e in res["engine"]:
            if e["event"] != "alert_received":
                say("   ", e["s"], e["event"], e.get("alert"), e.get("runbook"), e.get("service"), e.get("provider", ""),
                    (e.get("root_cause") or e.get("reason") or "")[:140])
    finally:
        w.stop()
        if sid:
            amtool("expire", sid)
        try:
            if any(switches().values()):
                say("  RESET after the run: switching the fault off by hand")
                call(service, "POST", f"/faults/{fault}?on=false")
        except RuntimeError:
            say("  RESET after the run: replacing the pod by hand")
            k("-n", "demo", "delete", "pod", "-l", f"app={service}")


if __name__ == "__main__":
    assert k("config", "view", "-o", f"jsonpath={{.clusters[?(@.name=='{CTX}')].cluster.server}}").startswith("https://127.0.0.1:")
    if sys.argv[1] == "control":
        run("latency", "control-latency", control=True)
    elif sys.argv[1] == "round":
        for f in FAULTS:
            run(f, f"{f}-{sys.argv[2]}")
    else:
        run(sys.argv[2], sys.argv[3])
