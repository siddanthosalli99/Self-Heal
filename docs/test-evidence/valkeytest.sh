#!/bin/bash
# Take Valkey away for 22 s and watch what the API answers (bugs 11 and 16). Local kind cluster only.
#   bash docs/test-evidence/valkeytest.sh | tee -a docs/test-evidence/step4-valkey-down.log
# The pod is deleted while the only node is cordoned, so its replacement can't start until the uncordon.
K="kubectl --context kind-self-heal"; N=self-heal-control-plane
trap '$K uncordon $N >/dev/null' EXIT
API=$($K -n demo get pod -l app=api --field-selector=status.phase=Running -o name | head -1)
echo; echo "# $(date -Is) image $($K -n demo get "$API" -o jsonpath='{.spec.containers[0].image}')"
$K -n demo exec "$API" -- python -c '
import threading, time, urllib.request as u, urllib.error as e
t0 = time.time(); out = []
def one(url):
    s = time.time() - t0
    try: c = u.urlopen(url, timeout=30).status
    except e.HTTPError as x: c = x.code
    except Exception as x: c = type(x).__name__
    out.append((round(s), url.split("//")[1], c, round(time.time() - t0 - s, 1)))
ts = []
for i in range(18):
    for url in ("http://localhost:8000/orders/stats", "http://frontend:8000/", "http://localhost:8000/healthz"):
        t = threading.Thread(target=one, args=(url,)); t.start(); ts.append(t)
    time.sleep(2)
[t.join() for t in ts]
for r in sorted(out, key=lambda r: (r[1], r[0])): print("+%ss %s -> %s in %ss" % r)' &
sleep 3; $K cordon $N; echo "deleting valkey at $(date +%T)"; $K -n demo delete pod -l app=valkey --wait=false
sleep 22; $K uncordon $N; echo "uncordoned at $(date +%T)"; wait %1
$K -n demo get pods --no-headers -l 'app in (api,frontend,worker,valkey)'
echo "API log:"; $K -n demo logs "$API" --since=60s | grep -E 'stats failed|unhandled' | cut -c30-180 | sort | uniq -c | head -4
