"""Ship a deliberately broken frontend through Git and watch. Reverts the commit at the end.

    .venv/bin/python docs/test-evidence/deploytest.py canary              # returns errors: the canary must roll back alone
    .venv/bin/python docs/test-evidence/deploytest.py crash <tag> <secs>  # crash loop: needs an approval; watch this long
"""
import json
import subprocess
import sys
import time

import livetest as lt

ROOT, VALUES = lt.HERE.parent.parent, "charts/demo-app/values.yaml"
TRAILER = "Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"
EDIT = {"canary": ('faultsOnStart: "" ', 'faultsOnStart: "errors" '), "crash": ("crashOnStart: false ", "crashOnStart: true ")}


def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def refresh():
    lt.k("-n", "argocd", "annotate", "application", "demo-app", "argocd.argoproj.io/refresh=normal", "--overwrite")


def rollout():
    s = json.loads(lt.k("-n", "demo", "get", "rollout", "frontend", "-o", "json"))["status"]
    return {"phase": s.get("phase"), "abort": bool(s.get("abort")), "canary": s.get("currentPodHash") != s.get("stableRS"),
            "message": (s.get("message") or "")[:160]}


def frontend_pods():
    out = {}
    for p in lt.pods("frontend"):
        c = p["status"].get("containerStatuses", [{}])[0]
        out[p["metadata"]["name"]] = [c.get("ready"), c.get("restartCount"), c.get("state", {}).get("waiting", {}).get("reason")]
    return out


def main(kind, tag, watch):
    lt.wait_ready()
    assert not git("status", "--porcelain", "--untracked-files=no"), "tracked files are modified"
    git("pull", "--rebase", "-q")
    w, log = lt.Watch(), []
    time.sleep(20)
    p = ROOT / VALUES
    old, new = EDIT[kind]
    text = p.read_text()
    assert old in text
    p.write_text(text.replace(old, new, 1))       # first match = frontend
    reverted = False
    try:
        git("commit", "-q", "-m", f"test: ship a broken frontend ({tag}, reverted next)\n\n{TRAILER}", "--", VALUES)
        bad = git("rev-parse", "HEAD")
        git("push", "-q", "origin", "main")
        t0 = time.time()
        lt.say(f"=== {tag}: pushed bad commit {bad[:7]} at {lt.iso(t0)}")
        refresh()
        last, end = None, None
        while time.time() - t0 < watch:
            try:
                now = {"rollout": rollout(), "pods": frontend_pods(), "alerts": lt.alerts()}
            except (RuntimeError, subprocess.TimeoutExpired, KeyError):
                continue
            if now != last:
                log.append({"s": round(time.time() - t0, 1), **now})
                lt.say(f"  +{log[-1]['s']}s", json.dumps(now))
                last = now
            if now["rollout"]["abort"] and len(now["pods"]) == 1 and not now["alerts"]:
                end = end or time.time()
                if time.time() - end > 45:
                    break
            rejected = [e["ts"] for e in lt.audit(t0) if e["event"] == "rejected"]
            if rejected and time.time() - rejected[0] > 180:     # long enough to see that nothing happens
                break
            time.sleep(4)
        aborted = next((x["s"] for x in log if x["rollout"]["abort"]), None)
        probes = [(t, ok) for t, ok, _ in w.probes if t >= t0]
        aud = [e for e in lt.audit(t0)]
        res = {"tag": tag, "bad_commit": bad, "pushed": lt.iso(t0), "canary_seen_s": next((x["s"] for x in log if x["rollout"]["canary"]), None),
               "aborted_s": aborted, "watched_s": round(time.time() - t0), "probes": len(probes), "bad_probes": sum(not ok for _, ok in probes),
               "human_clicks": sum(e["event"] in ("approved", "rejected") for e in aud),
               "engine": [{"s": round(e["ts"] - t0, 1), **{x: e[x] for x in e if x != "ts"}} for e in aud],
               "result": "PASS (rolled back)" if aborted is not None else "FAIL (never rolled back)"}
        runs = json.loads(lt.k("-n", "demo", "get", "analysisruns", "-o", "json"))["items"]
        d = lt.HERE / "runs" / tag
        d.mkdir(parents=True, exist_ok=True)
        (d / "result.json").write_text(json.dumps(res, indent=1) + "\n")
        (d / "timeline.jsonl").write_text("".join(json.dumps(x) + "\n" for x in log))
        (d / "analysisruns.json").write_text(json.dumps([{"name": r["metadata"]["name"], "created": r["metadata"]["creationTimestamp"],
                                                          "status": r.get("status")} for r in runs
                                                         if r["metadata"]["creationTimestamp"] >= lt.iso(t0)], indent=1) + "\n")
        (d / "probe.csv").write_text("unix_ts,ok_under_1s,seconds\n" + "".join(f"{t:.2f},{int(o)},{s}\n" for t, o, s in w.probes))
        (d / "pod-events.txt").write_text(lt.k("-n", "demo", "get", "events", "--sort-by=.lastTimestamp"))
        lt.say(f"  {res['result']}: canary +{res['canary_seen_s']}s, aborted +{aborted}s, {res['bad_probes']}/{res['probes']} bad probes")
        for e in res["engine"]:
            lt.say("   ", e["s"], e["event"], e.get("alert"), e.get("runbook"), e.get("service"), (e.get("reason") or e.get("root_cause") or "")[:140])
        reverted = True
        git("revert", "--no-edit", bad)
        git("commit", "--amend", "-q", "-m", f"Revert the broken frontend ({tag})\n\n{TRAILER}")
        git("push", "-q", "origin", "main")
        refresh()
        lt.say("  reverted and pushed", git("rev-parse", "--short", "HEAD"))
    finally:
        w.stop()
        if not reverted:
            lt.say("STOPPED EARLY: check git log, the bad commit may still be live")


if __name__ == "__main__":
    if sys.argv[1] == "canary":
        main("canary", "bad-deploy", 600)
    else:
        main("crash", sys.argv[2], int(sys.argv[3]))
