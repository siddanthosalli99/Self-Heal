# Architecture

A self-healing Kubernetes platform: it deploys code, watches it, diagnoses failures and fixes them safely. A small demo app is the test patient. Everything is free / open source.

## Diagram

```mermaid
flowchart LR
  dev[Developer push] --> gh[GitHub repo]
  gh --> ci[GitHub Actions<br/>lint · test · Trivy · build]
  ci -->|image :sha| ghcr[(GHCR)]
  ci -->|bump image tag| gh

  subgraph cluster[Kubernetes cluster — kind locally, k3s on EC2 for cloud runs]
    argo[Argo CD<br/>app-of-apps] -->|sync| rollouts[Argo Rollouts<br/>canary]
    rollouts --> app[Demo app<br/>frontend · api · worker<br/>Postgres · Valkey]

    app -->|/metrics| prom[Prometheus]
    app -->|JSON logs| alloy[Alloy] --> loki[Loki]
    prom --> graf[Grafana]
    loki --> graf
    prom -->|canary analysis| rollouts
    prom --> am[Alertmanager]

    am -->|webhook| engine[Runbook engine]
    engine <-->|evidence + proposal| agent[AI triage agent<br/>read-only tools]
    agent -.->|PromQL / LogQL / kubectl get| prom
    engine -->|approved runbook only| app
    engine --> audit[(Audit log)]
  end

  gh -->|watched by| argo
  ghcr --> app
  agent -->|OpenAI-compatible API| llm[Groq / Gemini free tier<br/>→ Ollama → rules]
  engine -->|diagnosis + approval link| slack[Slack webhook]
  slack --> human[Approval page]
  human -->|approve / reject| engine
```

## The four stories it demonstrates

| Story | Path through the diagram |
|---|---|
| **Normal deploy** | push → CI builds and scans image → CI bumps tag in Git → Argo CD syncs → Rollouts deploys |
| **Bad deploy** | Rollouts sends a small slice of traffic to the new version → Prometheus analysis sees errors → automatic rollback |
| **3 a.m. incident** | alert → Alertmanager → runbook engine → agent investigates (read-only) → proposes a runbook → engine validates → low risk runs, risky waits for Slack approval → verify → undo if not recovered → audit log |
| **Next morning** | a postmortem is written by hand from the audit log (`docs/postmortems/`); drafting it automatically as a pull request is not built |

## Namespaces

| Namespace | Contents |
|---|---|
| `demo` | frontend, api, worker, Postgres, Valkey, the public page |
| `argocd` | Argo CD |
| `argo-rollouts` | Rollouts controller |
| `monitoring` | Prometheus, Alertmanager, Grafana, Sloth |
| `logging` | Loki, Alloy |
| `kube-system` | Sealed Secrets controller (its default) |
| `remediation` | runbook engine, triage agent, approval page |
| `chaos-mesh` | only during chaos tests, removed afterwards |

## Safety boundaries

1. **The agent can't change anything.** Its ServiceAccount is read-only (`get`/`list`/`watch`), and it only returns JSON: a runbook ID plus parameters.
2. **The engine trusts nothing the agent says.** It checks that the runbook exists, its preconditions hold, the parameters are within bounds (e.g. scale ≤ N replicas), and its rate limit / cooldown allows it. **If the agent picks a different fix than `rules.yaml`, it always waits for a human**, even a low-risk one; if the agent says "none", fails or answers garbage, `rules.yaml` decides. So the AI can't make the platform do *more* on its own. It can make it *slower*: if it disagrees with the rules, the `rules.yaml` fix waits until a human rejects the suggestion or the link expires (12 min).
3. **Risk tiers.** Low-risk runbooks run automatically. Medium/high ones wait for a single-use, expiring approval link.
4. **Verify, then undo.** Every runbook checks the alert cleared; if not, it reverts itself when it can (scale-up) and always escalates to a human.
5. **Logs are untrusted input.** Tool output goes into the prompt clearly delimited, and instructions inside it are ignored (tested with an injected log line).
6. **No AI needed to heal.** The rule-based alert → runbook mapping always works, even if every model is unavailable.
7. **Git is the only way in.** Argo CD applies what's in Git, and secrets live there only as Sealed Secrets.
8. **Network policies.** Other apps in the cluster can't reach the engine, the agent or the demo (its fault switches and Valkey have no login). The engine takes calls from `monitoring` (Alertmanager) and `launchpad` (its website, with a token). The agent only takes them from the two engines.
9. **The public page can't do much.** It is the only pod that strangers reach. They pick one of five faults, one at a time, and only when the engine is able to repair it. Its token reads incidents and can't approve anything.

## Resource budget (16 GB laptop)

Measured: an empty kind node uses ~550 MB, the full stack ~4 GB. The limit is ~8 GB, leaving room for the OS, browser and (when needed) Ollama. Every workload sets requests/limits; Prometheus and Loki keep 1–2 days of data.
