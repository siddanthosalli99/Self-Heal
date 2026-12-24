# Demo video script (about 4 min 45 s)

One live failure, from break to heal. The wait for the alert (about 95 s) is when you explain the architecture, so there is nothing to cut.

Rehearsed on 2026-12-22 with the API latency fault: page slow at 0:00, alert at 1:34, fix at 1:39, page fast again by 1:50, fix logged as verified at 3:39 (all counted from the moment the fault is switched on).

Rehearsed again on 2026-12-24, after the last changes: alert at 1:25, fix at 1:42, page fast again by 1:53, verified at 3:42 ([log](test-evidence/final-check.log)).

## Before recording

1. `make status`: every pod is Running (`postgres-app-role` is a finished job and says Completed). Nothing is firing in Grafana.
   Launchpad may keep running: it has its own healer, which only watches the demo's api.
2. Leave **at least 15 minutes** since the last fault or restart. The engine has a 10-minute cooldown per service, and old events mislead the AI.
3. Open four terminals:

```bash
kubectl --context kind-self-heal -n demo port-forward svc/frontend 18080:8000
```

```bash
kubectl --context kind-self-heal -n demo port-forward svc/api 18081:8000
```

```bash
kubectl --context kind-self-heal -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80
```

```bash
make approvals
```

4. Open these tabs: the shop (http://localhost:18080), Grafana's "Demo app" dashboard (http://localhost:3000), the Slack channel, the GitHub repo.
5. **Hide secrets.** Don't show the Grafana password, `.env`, or an approval link that is still valid.

## Script

**0:00 – 0:25 · What it is** *(screen: README)*

> "This is a Kubernetes platform that repairs itself. It deploys from Git, spots failures, works out the cause and applies a fix from an approved list. An AI agent helps with the diagnosis, but it can't run anything. It all runs on my laptop, at zero cost."

**0:25 – 0:45 · Healthy** *(screen: the shop, then Grafana)*

> "This small shop is my test patient. The page loads in about 40 milliseconds, and the dashboard is quiet. Now I'll break it."

**0:45 · Break it** *(screen: terminal, then refresh the shop)*

```bash
curl -X POST "localhost:18081/faults/latency?on=true"
```

> "Every API request now takes two extra seconds. Look at the page: it's slow. But every Kubernetes health check is still green, so Kubernetes won't do anything."

**1:00 – 2:15 · While the alert builds** *(screen: architecture diagram, then the Grafana latency graph climbing)*

> "Prometheus needs about a minute and a half, because I want a sustained problem and not one slow request. When the alert fires, it goes to my runbook engine. The engine asks the AI agent, which reads metrics, logs and events with read-only access. The engine then checks the answer: is this fix on the list, is this service allowed, did we just try this, is the alert real? If the AI agrees with my fixed rules, a low-risk fix runs. If they disagree, it waits for me."

**2:15 – 3:00 · It heals** *(screen: Slack, then refresh the shop)*

> "There are two alerts, API and frontend. For the API, the AI and the rules agree, so the engine restarts it by itself. The frontend is only slow while it waits for the API, so restarting it would be useless. The engine sees that the API it needs is broken too, and leaves the frontend alone."
>
> *(refresh)* "And the page is fast again. I didn't touch anything."

**3:00 – 3:50 · Numbers and honesty** *(screen: README results)*

> "I tested it with chaos experiments. On a slow network path, the app never recovered without automation, and took 85 seconds with it. For a killed pod it made no difference, because Kubernetes already handles that. The AI picks the wrong fix almost half the time, which is why it only advises. One game day showed a disagreement leaving the app broken for ten minutes. I wrote the postmortem and changed the engine."

**3:50 – 4:25 · The same thing on AWS** *(screen: repo, `infra/terraform`, a postmortem)*

> "The same repo rebuilds all of this on AWS with Terraform. The code, the postmortems and the raw results are public."

**4:25 · Proof, and close** *(screen: terminal; not before 4:25, "verified" is logged 3 min 39 s after the break)*

```bash
make audit
```

> "Every decision is in the audit log: the alert, the diagnosis, the fix, and 'verified', which means the alert stayed clear for a minute. The frontend's alert ended with 'resolved: api works again', without a restart."

## If something goes differently

| What you see | What to do |
|---|---|
| The AI is asked about the frontend after all | The API works again, but the frontend still has an alert, so it is treated as a problem of its own. Read out what the AI says |
| The AI answers "none" for the API | The rules restart it anyway, at the same moment. Say: "The AI had no fix to offer, so my fixed rules decided." It happened in the last rehearsal: a release minutes earlier made the AI suspect that one. So don't push or deploy right before recording |
| The AI disagrees about the API, so nothing runs | Open the Slack link and click Reject. The rules fix runs right away |
| "blocked: cooldown" | You recorded too soon after the last run. Wait 10 minutes |
| No AI message | The free quota is used up or the network is down. The rules still fix it. Say so, it's a feature |
| You want to stop | `curl -X POST "localhost:18081/faults/latency?on=false"` |

After a restart, the terminal with the API port-forward has to be started again.

**Bad deploys:** the canary rollback isn't in the live part, because it needs a broken commit and a revert. Show the timeline in `docs/results.md` if someone asks.
