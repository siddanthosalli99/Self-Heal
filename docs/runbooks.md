# Runbooks

The runbook engine (`remediation/engine/`) turns a `Demo*` alert into one approved, bounded action.
Runbooks are YAML in `remediation/runbooks/`; the alert → runbook rules are in `rules.yaml`.

```
Alertmanager webhook ─► rules.yaml ─► safety checks ─► low risk: run
                                         │               medium/high: approval link (Slack) ─► run
                                         ▼
                                  blocked + "needs a human"     run ─► verify (alert clear 60 s) ─► undo / escalate if not
```

## Catalog

| Runbook | Action | Risk | Targets | Cooldown | Undo |
|---|---|---|---|---|---|
| `restart-service` | rolling restart (`spec.restartAt`); if no pod is available, delete the pods instead | low | frontend, api, worker | 10 min | none (escalate) |
| `restart-worker-requeue` | move `processing` → `jobs` in Valkey, then restart | low | worker | 10 min | none (escalate) |
| `scale-up` | +1 replica, max 3 | medium | frontend, api, worker | 15 min | scale back |
| `abort-rollout` | abort the canary (`status.abort`) | high | frontend, api, worker | 30 min | none (escalate) |

| Alert | Runbook |
|---|---|
| DemoHighErrorRate | restart-service |
| DemoHighLatency | restart-service |
| DemoDBConnectionsExhausted | restart-service on **api** (it holds the connections) |
| DemoWorkerQueueBacklog | restart-worker-requeue |
| DemoCrashLooping | abort-rollout |
| DemoContainerOOMKilled, DemoPostgresDown | none: reported, a human decides |

`scale-up` has no rule on purpose: more replicas don't clear a per-pod fault. The AI agent (Phase 7) can choose it.

## Safety checks (in order, all in `Engine.check`)

1. **Blast radius:** the service must be in the runbook's `targets`, and the alert must be in `rules.yaml`. These allowlists also keep webhook text out of PromQL.
2. **One at a time per service:** no second action while one is running or verifying.
3. **Cooldown** per runbook + service, and a **global rate limit** (6 actions/hour). Both are rebuilt from the audit log at startup, so a restart doesn't reset them.
4. **Don't trust the webhook:** the alert must be firing in Prometheus (`ALERTS{...}`) right now. If Prometheus can't be reached, nothing runs and Slack says so.
5. **Preconditions:** `scale-up` below `max_replicas`; `abort-rollout` only while a canary is in progress.

Approval requests are re-checked when approved, because the world may have changed while waiting.

## Approvals

Messages (fixes, blocks, escalations, approval links) go to Slack `#incidents` through an incoming webhook (SealedSecret `slack-webhook`, made with `make slack-seal`). Without it, they go to the engine log.

- Link: `http://localhost:8090/approvals/<id>?token=<random>`. Run `make approvals` (port-forward) and open it.
- Expires after 12 min (before Alertmanager re-sends the alert at 15), works once, wrong token = invalid. An AI suggestion that is blocked by a safety check, rejected, or expires with the alert still firing is replaced by the `rules.yaml` fix (same safety checks). It also ends early if the suggested fix has meanwhile run for another alert and its own alert still fires: approving it would only hit the cooldown. High-risk requests never end early. Any other request that expires with the alert still firing does nothing, but is logged and reported in Slack. GET only shows the request; the buttons POST, so a link preview can't approve anything.
- Pending approvals live in memory: an engine restart cancels them (the safe direction). Alertmanager re-sends a still-firing alert every 15 min, which makes a new request.

## Verify and undo

After acting, the engine waits 30 s, then needs the alert to stay clear in Prometheus for 60 s within `verify_timeout_seconds` (300 s).
If it doesn't: undo when the action has an inverse (`scale-up`), then post "needs a human". A restart or abort can't be un-done, so those only escalate.

## Audit log

Append-only JSON lines at `/data/audit.jsonl` (PVC) and on stdout (so Loki has a copy). `make audit` shows the last 30.
Events: `alert_received`, `triage` (provider, pick, confidence, tokens) / `triage_failed`, `no_runbook`, `blocked` (+ reason), `approval_requested`, `approved`/`rejected`/`approval_expired`, `action_started`, `dry_run`, `requeued`, `action_done`, `verified`, `verify_failed`, `undone`, `action_failed`. Approval tokens are never logged there.

## Kill switches

- `dryRun: true` in `charts/runbook-engine/values.yaml`: log what would be done, touch nothing.
- Delete a rule from `rules.yaml` to stop automating one alert.
- `triageUrl: ""` in `charts/runbook-engine/values.yaml`: no AI agent, rules only.

## GitOps and the engine

Argo CD self-heal would undo a restart or scale-up, so the demo-app Argo CD app ignores `/spec/replicas` and `/spec/restartAt` on Rollouts (like it would for an HPA). An abort only writes `status`, which Argo CD never touches. After an abort, Git still has the bad version: revert the commit.

The next real deploy applies the whole manifest, so it also sets the replica count back to Git's value. Don't add `RespectIgnoreDifferences=true` to prevent that: it silently dropped new api and worker images (see the comment in `platform/argocd/apps/demo-app.yaml`).

## RBAC

ServiceAccount `remediation/runbook-engine`, Role in `demo` only: `get, patch` on `rollouts`, `patch` on `rollouts/status`, `deletecollection` on pods (used only for a restart when no pod is available). It can't read Secrets or touch any other namespace.

Who may call it: only the namespaces in `allowFrom` (`charts/runbook-engine/values.yaml`), through a NetworkPolicy. `make approvals` is not affected, because a port-forward doesn't cross the pod network.

## The AI triage agent (Phase 7)

On every firing alert the engine POSTs `{alert, service, runbook catalog, rules.yaml pick}` to `triage-agent` (60 s timeout) and gets back `{summary, root_cause, evidence, confidence, runbook, service}`.

| Agent answer | What the engine does |
|---|---|
| same runbook + service as `rules.yaml` | normal path (low risk runs on its own) |
| a different runbook or service, or a runbook for an alert with no rule | **waits for approval** (Slack link says "AI suggestion"); blocked, rejected, ignored or already used up → the `rules.yaml` fix, if there is one |
| `none`, timeout, error, malformed | `rules.yaml` decides, as before |

Either way the pick goes through the same `check()`: allowlisted runbook, target inside its blast radius, cooldown, rate limit, alert really firing.
The diagnosis is posted to Slack with links and Slack markup stripped (the model's text comes from untrusted logs).
Agent RBAC: ServiceAccount `remediation/triage-agent`, `get, list` on pods, pods/log, events and Rollouts in `demo`. Nothing that writes.
