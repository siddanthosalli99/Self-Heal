"""Run one chaos experiment and measure MTTD and MTTR.

    .venv/bin/python platform/chaos/gameday.py network-delay            # platform heals on its own
    .venv/bin/python platform/chaos/gameday.py network-delay --manual   # alerts silenced: no automation

MTTD = chaos applied -> first Demo* alert firing in Prometheus.
MTTR = chaos applied -> the frontend page works again for a user (200 in under 1 s) and stays that way.
The user is a probe inside the cluster, once a second. Results are appended to results.jsonl.
"""
import argparse
import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

HERE = Path(__file__).parent
PROM, AM = "http://localhost:19090", "http://localhost:19093"
SLOW = 1.0         # seconds; a page slower than this counts as broken (same limit as DemoHighLatency)
STABLE = 60        # good for this long = recovered
MIN_WATCH = 150    # give a slow alert time to fire even if users recover at once
CAP = 600          # give up: "a human would be needed"
CAP_MANUAL = 360   # nothing will fix it, so waiting longer proves nothing (covers the 4 min of db-down + recovery)

# Runs in the loadgen pod, which no experiment or runbook touches. Stdlib only, to stay small.
# Exits when stdin closes: killing `kubectl exec` alone leaves it running (4 leftovers OOM-killed the pod once).
PROBE = """
import os, sys, threading, time, urllib.request
threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
while True:
    t = time.time()
    try:
        ok = urllib.request.urlopen("http://frontend:8000/", timeout=3).status == 200
    except Exception:
        ok = False
    print(t, int(ok), round(time.time() - t, 3), flush=True)
    time.sleep(max(0, 1 - (time.time() - t)))
"""


def kubectl(*args):
    return subprocess.run(["kubectl", "--context", "kind-self-heal", *args], check=True, capture_output=True, text=True).stdout


def recovery(probes, t0, stable=STABLE):
    """(first bad, recovered) in seconds after t0. Recovered = first good probe after the last bad one,
    or None if fewer than `stable` good seconds followed it. (None, None) = users never noticed."""
    probes = [(t, ok) for t, ok in probes if t >= t0]
    bad = [t for t, ok in probes if not ok]
    if not bad:
        return None, None
    after = [t for t, _ in probes if t > bad[-1]]
    recovered = after[0] - t0 if after and after[-1] - after[0] >= stable else None
    return bad[0] - t0, recovered


def alerts():
    r = httpx.get(f"{PROM}/api/v1/query", params={"query": 'ALERTS{alertname=~"Demo.*"}'}, timeout=10).json()
    return {(a["metric"]["alertname"], a["metric"].get("service")): a["metric"]["alertstate"] for a in r["data"]["result"]}


def wait_quiet(timeout=600):
    end = time.time() + timeout
    while alerts():
        if time.time() > end:
            sys.exit("Demo alerts are still active; the app is not healthy, not starting")
        time.sleep(10)


def silence(minutes):
    now = datetime.now(timezone.utc)
    body = {"matchers": [{"name": "alertname", "value": "Demo.*", "isRegex": True, "isEqual": True}],
            "startsAt": now.isoformat(), "endsAt": (now + timedelta(minutes=minutes)).isoformat(),
            "createdBy": "gameday.py", "comment": "game day without automation"}
    r = httpx.post(f"{AM}/api/v2/silences", json=body, timeout=10)
    r.raise_for_status()
    return r.json()["silenceID"]


def main(name, manual):
    manifest = str(HERE / "experiments" / f"{name}.yaml")
    procs = [subprocess.Popen(["kubectl", "--context", "kind-self-heal", "-n", "monitoring", "port-forward", *a],
                              stdout=subprocess.DEVNULL)
             for a in (["svc/kube-prometheus-stack-prometheus", "19090:9090"],
                       ["svc/kube-prometheus-stack-alertmanager", "19093:9093"])]
    probes, sid, cap = [], None, CAP_MANUAL if manual else CAP
    try:
        time.sleep(3)
        wait_quiet()
        prober = subprocess.Popen(["kubectl", "--context", "kind-self-heal", "-n", "demo", "exec", "-i", "deploy/loadgen", "--",
                                   "python", "-u", "-c", PROBE],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        procs.append(prober)

        def read():
            for line in prober.stdout:
                t, ok, took = line.split()
                probes.append((float(t), ok == "1" and float(took) < SLOW))
        threading.Thread(target=read, daemon=True).start()
        time.sleep(20)
        if len(probes) < 10 or sum(not ok for _, ok in probes) > 1:
            sys.exit(f"baseline is not healthy, not starting: {probes}")
        if manual:
            sid = silence(cap // 60 + 15)

        t0 = time.time()
        kubectl("apply", "-f", manifest)
        print(f"{name} ({'manual' if manual else 'auto'}) started {datetime.now():%H:%M:%S}", flush=True)
        fired = {}
        while (elapsed := time.time() - t0) < cap:
            for (alert, service), state in alerts().items():
                if state == "firing" and (alert, service) not in fired:
                    fired[alert, service] = round(elapsed)
                    print(f"  +{elapsed:.0f}s {alert} {service} firing", flush=True)
            if prober.poll() is not None:
                sys.exit("the probe died, this run is not valid")
            first_bad, recovered = recovery(list(probes), t0)
            if elapsed > MIN_WATCH and (first_bad is None or recovered is not None):
                break
            time.sleep(5)
        first_bad, recovered = recovery(list(probes), t0)
        audit = [json.loads(x) for x in kubectl("-n", "remediation", "exec", "deploy/runbook-engine", "--",
                                                "cat", "/data/audit.jsonl").splitlines() if x.strip()]
        actions = [{"s": round(e["ts"] - t0), **{k: e[k] for k in ("event", "alert", "runbook", "service", "reason") if k in e}}
                   for e in audit if e["ts"] >= t0 and e["event"] not in ("alert_received", "triage")]
        ai = kubectl("-n", "remediation", "get", "deploy", "runbook-engine", "-o",
                     "jsonpath={.spec.template.spec.containers[0].env[?(@.name=='TRIAGE_URL')].value}")
        result = {"experiment": name, "automation": "none" if manual else "ai+rules" if ai else "rules",
                  "started": datetime.fromtimestamp(t0).isoformat(timespec="seconds"),
                  "mttd_s": min(fired.values(), default=None), "alerts": {f"{a}/{s}": t for (a, s), t in fired.items()},
                  "user_impact_from_s": first_bad and round(first_bad, 1), "mttr_s": recovered and round(recovered, 1),
                  "bad_probes": sum(1 for t, ok in probes if t >= t0 and not ok),
                  "probes": sum(1 for t, _ in probes if t >= t0), "engine": actions}
        with (HERE / "results.jsonl").open("a") as f:
            f.write(json.dumps(result) + "\n")
        print(json.dumps(result, indent=1), flush=True)
    finally:
        try:
            kubectl("delete", "-f", manifest, "--ignore-not-found", "--timeout=60s")
            wait_quiet()                 # before the silence ends, or the engine would act on leftovers
        finally:
            if sid:
                httpx.delete(f"{AM}/api/v2/silence/{sid}", timeout=10)
            for p in procs:
                p.terminate()


def self_check():
    ok = lambda a, b: [(t, True) for t in range(a, b)]     # noqa: E731
    bad = lambda a, b: [(t, False) for t in range(a, b)]   # noqa: E731
    assert recovery(ok(0, 200), 10) == (None, None)
    assert recovery(bad(0, 5) + ok(5, 200), 10) == (None, None)                    # trouble before t0 is ignored
    assert recovery(ok(0, 15) + bad(15, 40) + ok(40, 200), 10) == (5, 30)
    assert recovery(ok(0, 15) + bad(15, 40) + ok(40, 60), 10) == (5, None)         # not stable yet
    assert recovery(ok(0, 15) + bad(15, 20) + ok(20, 50) + bad(50, 51) + ok(51, 200), 10) == (5, 41)  # relapse


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("experiment", choices=sorted(f.stem for f in (HERE / "experiments").glob("*.yaml")))
    p.add_argument("--manual", action="store_true", help="silence the alerts, so nothing is automated")
    args = p.parse_args()
    self_check()
    main(args.experiment, args.manual)
