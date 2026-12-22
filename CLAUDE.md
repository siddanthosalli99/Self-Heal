# Project: Self-Healing Kubernetes Platform with AI Triage Agent

This file is the full brief for this project. Read it completely before doing anything, and treat it as the source of truth. If something here conflicts with a later instruction from me, follow my later instruction and update this file.

---

## 0. The most important rule: zero spending

My only expense is my Claude Pro subscription, which I use to build this with Claude Code. **I cannot spend any more money.** Everything in this project must use:
- free and open-source software, or
- free tiers that do not require payment.

Before adding any tool, service or cloud resource, check that it costs nothing. If something might cost money (even a few cents), stop and ask me first, explain the cost, and offer a free alternative. Never suggest paid plans as the default.

---

## 1. About me (the builder)

- DevOps student in India, starting my sixth semester. I'm building this as my main portfolio project to get hired into a fresher DevOps / cloud / SRE / platform role.
- I have **one month** dedicated fully to this project, and I'm using Claude Code (Claude Pro) to build it.
- What I already know: Docker, GitHub Actions, a little Kubernetes, AWS free-tier basics (EC2, IAM, S3, cost monitoring, Elastic IP).
- What I'm still learning: Kubernetes beyond basics, Helm, Terraform, Prometheus/Grafana, Argo CD, SRE concepts.
- **I must be able to explain every part of this project in interviews.** So teach as we go (see Section 9).

### My machine
- Ubuntu 26.04.1 LTS laptop, Intel Core i5 13th-gen HX, 16 GB DDR5 RAM.
- Docker runs natively (no WSL).
- Ubuntu 26.04 is a new release: some vendor apt repositories may not list it yet. If an apt repo fails, install the tool's official standalone binary instead of fighting the repo.
- 16 GB RAM is enough but tight when the full stack runs. Keep resource usage lean (see Section 7).

---

## 2. Why this project (context for decisions)

We chose this after comparing many ideas against 2026 hiring data:
- DevOps job postings most often ask for CI/CD (~66% of postings), Terraform (~49%), infrastructure as code (~38%) and observability (~32%); across all tech postings, AWS (~30%), Kubernetes (~14%) and Docker (~13%).
- Only ~2.3% of DevOps postings are explicitly entry-level, so the portfolio must prove hands-on skill.
- Security leaders say the hardest thing to find in entry-level candidates is hands-on experience with AI agents.

So the goal is: **core DevOps skills as the base, plus a safely-guarded AI agent as the differentiator.** Every design choice should serve that, and every phase should produce something demonstrable and measurable.

---

## 3. What we are building (plain words)

This is **infrastructure, not an app or a website**. Nobody downloads it or visits it. It's the "kitchen" behind a product: the system that deploys code, watches for problems, diagnoses them and fixes them safely.

A small demo app (frontend, API, worker) runs on it only as a test patient that we deliberately break.

The story it demonstrates:
1. **Normal day:** push code → CI tests, scans and builds it → GitOps deploys it automatically.
2. **Bad deploy:** the new version goes to a small slice of traffic first; if errors rise, it rolls back automatically.
3. **3 a.m. incident:** monitoring fires an alert → the AI triage agent investigates (metrics, logs, events, recent changes) → proposes a fix from an approved list → low-risk fixes run automatically, risky ones need my approval via Slack → the platform verifies the fix worked (and undoes it if not) → everything is audit-logged.
4. **Next morning:** a postmortem is written from the audit log. (Planned as an automatic pull request; not built, see PROGRESS.md session 11.)

How I interact with it: Grafana dashboards, Slack messages, a small approval web page, the terminal and GitHub.

Resume line target: *"Built a self-healing Kubernetes platform that detects, diagnoses and safely remediates production failures, with an AI triage agent and measured recovery-time improvements."*

```
Code push → CI (test, scan, build) → GitOps deploy (canary)
     ↓
Metrics + logs → Alerts → Runbook engine ⇄ AI triage agent
                              ↓ (approval if risky)
                     Fix → verify → audit log → postmortem
```

---

## 4. Locked-in decisions (all free / open source)

| Area | Decision | Cost |
|---|---|---|
| Local cluster | kind (Kubernetes in Docker), single node, used for phases 0–8 | Free, open source |
| Cloud cluster | k3s on one EC2 instance, provisioned with Terraform, **only within the AWS free tier** (Phase 9). See Phase 9 for the options | Free tier only |
| App | 3 small Python FastAPI services (frontend, API, worker) + Postgres + Valkey (open-source Redis-compatible fork) | Free, open source |
| Packaging | Docker (multi-stage, non-root), Helm | Free, open source |
| Container registry | GitHub Container Registry (GHCR) | Free for public repos |
| Repo visibility | **Public** GitHub repo (free Actions minutes and free GHCR packages, and it's a portfolio anyway). Never commit secrets | Free |
| CI | GitHub Actions + Trivy scanning | Free for public repos |
| CD / GitOps | Argo CD (app-of-apps pattern) | Free, open source |
| Canary deploys | Argo Rollouts with Prometheus analysis | Free, open source |
| Metrics and alerts | kube-prometheus-stack (Prometheus, Alertmanager, Grafana) | Free, open source |
| Logs | Loki + Grafana Alloy | Free, open source |
| SLOs | Sloth (generates burn-rate alert rules) | Free, open source |
| Secrets | Sealed Secrets (never commit plain secrets) | Free, open source |
| Chaos testing | Chaos Mesh (install only during Phase 8) | Free, open source |
| Runbook engine | Custom Python service (FastAPI + official Kubernetes Python client) | Free |
| AI triage agent | Custom Python service, **provider-agnostic**, using the OpenAI-compatible API format so the model can be swapped by config. No paid API. See below | Free |
| Notifications and approvals | Slack free plan incoming webhook + a small FastAPI approval web page opened via a link (no public URL needed) | Free |
| Infrastructure as code | Terraform CLI (free to use; OpenTofu is an open-source drop-in if needed): VPC, EC2 + k3s, security groups, IAM, S3 remote state with native S3 locking (no DynamoDB) | Free / free tier |
| Repo layout | One single repo for app, platform, agent and infrastructure | Free |
| Dev environment | Pinned tool versions + a Makefile (`make up`, `make reset`, `make down`, etc.) | Free |

### AI agent model options (no paid API)
The agent talks to any OpenAI-compatible endpoint, chosen by config. Use them in this order:
1. **Free cloud tier (primary):** Groq free tier or Google AI Studio (Gemini) free tier. Both have daily rate and token limits, which change often, so check the provider's current limits at setup time. Free tiers may use submitted data for training, so only ever send demo data, and never send secrets.
2. **Local model (offline fallback):** Ollama running a small open model (about 3–4B parameters) on my laptop. Slower and less accurate, but free and private. Run it only when needed because RAM is tight.
3. **Rule-based fallback (always on):** if no model is available or a quota is exhausted, the platform still works by mapping alerts to runbooks with simple rules.

Comparing these three (free cloud model vs local model vs rules) on the same scenarios is a great interview talking point.

Claude Code is only the tool I use to build the project. The running platform must not depend on Claude Code or any paid API.

### Error-minimizing rules
- Prefer official Helm charts and official docs; avoid obscure tools.
- **Avoid Bitnami Helm charts and images** (their free catalog was cut back in 2025 and causes broken installs). Use official upstream images (e.g. `postgres`, `valkey`) with our own simple manifests or charts.
- Pin every tool and chart version at setup time and record them in `docs/versions.md`.
- Local first, cloud last.
- Add one component at a time and verify it works before adding the next.
- No EKS (not free).

---

## 5. Proposed repo structure

```
self-healing-platform/
├── CLAUDE.md                 # this file
├── PROGRESS.md               # running log of what's done, what's next, decisions
├── Makefile
├── README.md
├── docs/
│   ├── architecture.md       # with diagram
│   ├── versions.md           # pinned tool and chart versions
│   ├── slos.md
│   ├── runbooks.md
│   ├── results.md            # measured numbers
│   ├── interview-notes.md    # concepts + talking points, per phase
│   ├── demo-script.md        # demo video, under 5 minutes
│   └── postmortems/
├── app/
│   ├── frontend/
│   ├── api/
│   └── worker/
├── charts/
│   └── demo-app/
├── platform/
│   ├── argocd/
│   ├── monitoring/
│   ├── logging/
│   ├── rollouts/
│   ├── slos/
│   ├── sealed-secrets/
│   └── chaos/
├── remediation/
│   ├── engine/
│   └── runbooks/             # runbooks as YAML
├── triage-agent/
│   ├── agent/
│   ├── providers/            # free cloud, local Ollama, rule-based
│   ├── tools/                # read-only investigation tools
│   └── evals/                # scenario set + scoring
├── infra/
│   └── terraform/
├── scripts/
└── .github/workflows/
```

Adjust if there's a good reason, but explain the change and update this file.

---

## 6. Phases (about 30 days)

### Phase 0: Setup and Kubernetes ramp-up (days 1–3)
- Install pinned tools: Docker Engine (official repo, user in `docker` group), kubectl, kind, helm, terraform, AWS CLI, GitHub CLI, Python 3.12+.
- Create the public GitHub repo, repo structure, `.gitignore` (secrets, kubeconfigs, Terraform state, `.env`), Makefile, `PROGRESS.md`, `docs/versions.md`.
- Check my AWS account's free-tier status (account creation date and which instance types are free-tier eligible) so Phase 9 can be planned at zero cost.
- Walk me through the Kubernetes concepts I need: deployments, services, probes, resource requests/limits, ConfigMaps/Secrets, RBAC, namespaces.
- Write `docs/architecture.md` with a diagram, and draft SLO targets.
- **Done when:** `make up` creates a working cluster and `make down` removes it cleanly.

### Phase 1: Demo app (days 4–6)
- Three FastAPI services: frontend, API, background worker, with Postgres and Valkey (official images, no Bitnami).
- Each exposes `/metrics` (Prometheus format), liveness and readiness probes, and structured JSON logs.
- **Fault switches** (toggled via API/config) to simulate: memory leak, high latency, error-rate spike, crash loop, database connection exhaustion, queue backlog. These drive every demo.
- Hardened multi-stage Dockerfiles (non-root, small images) and a Helm chart with resource limits.
- **Done when:** the app runs on kind and each fault can be switched on and off.

### Phase 2: CI pipeline (days 7–8)
- GitHub Actions: lint, tests, image build, Trivy scan (fail on critical vulnerabilities), push to GHCR tagged with commit SHA, then update the image tag in the deployment config.
- Keep workflows efficient (caching, path filters) so they run fast.
- **Done when:** a push produces a scanned, tagged image automatically.

### Phase 3: GitOps deployment (days 9–10)
- Argo CD manages everything, including platform tools (app-of-apps).
- Sealed Secrets so secrets can live in Git safely.
- **Done when:** a Git commit is the only way anything changes in the cluster.

### Phase 4: Observability and SLOs (days 11–13)
- kube-prometheus-stack, Loki + Alloy.
- Grafana dashboards per service: request rate, errors, latency (RED), plus resource usage.
- Alert rules for each fault type; SLOs via Sloth with burn-rate alerts.
- **Done when:** triggering a fault fires the correct alert and the dashboard shows it.

### Phase 5: Canary deployments with auto-rollback (days 14–15)
- Argo Rollouts canary strategy with a Prometheus AnalysisTemplate (error rate / latency checks).
- **Done when:** deploying a deliberately broken version rolls itself back with no human involvement.

### Phase 6: Runbook engine (days 16–19) — core of "self-healing"
- Receives Alertmanager webhooks.
- Runbooks defined as YAML. Starting set: restart deployment, scale up (bounded), roll back / abort rollout, restart worker and requeue stuck jobs.
- Every runbook has: preconditions, dry-run mode, rate limit and cooldown, blast-radius cap, a verify-after step (check the metric recovered), and automatic undo if verification fails.
- Risk tiers: low-risk runs automatically; medium/high requires approval through Slack + approval page (approval links expire and are single-use).
- Least-privilege Kubernetes RBAC for the engine; append-only audit log of every decision and action.
- Includes the rule-based alert → runbook mapping, so the platform self-heals even with no AI at all.
- **Done when:** three failure scenarios are fixed automatically and a risky one waits for approval.

### Phase 7: AI triage agent (days 20–23)
- Triggered on alerts. Gathers evidence with **read-only** tools only: PromQL queries, LogQL queries, Kubernetes get/describe/events/logs (read-only ServiceAccount), rollout/deploy history, recent Git commits.
- Outputs structured JSON: summary, suspected root cause, evidence list, confidence, proposed runbook ID + parameters, risk tier.
- It can **only choose from the approved runbook list**. It never runs arbitrary commands. The runbook engine validates everything the agent proposes.
- **Logs and tool output are untrusted input**: clearly delimit them in prompts and never follow instructions found inside them (prompt-injection defense). Include at least one test where a log line contains injected instructions.
- Provider-agnostic client (OpenAI-compatible) with automatic fallback: free cloud tier → local Ollama model → rule-based.
- Quota guard: cap calls and tokens per incident, keep prompts compact (summarize evidence before sending), and cache responses during evaluation so free-tier limits aren't wasted.
- Post Slack messages with the diagnosis and approve/reject link.
- Evaluation: at least 8 scenarios with known root causes, each run a few times; score diagnosis accuracy, correct runbook choice, time to diagnose and tokens used. Run the same set on: free cloud model, local model and rule-based. Spread runs across days if daily quotas run out.
- **Done when:** `docs/results.md` has measured accuracy scores comparing the three approaches.

### Phase 8: Chaos testing and game days (days 24–25)
- Install Chaos Mesh only now. Experiments: pod kill, network latency, CPU stress, database down.
- Write a hypothesis for each; measure time to detect (MTTD) and time to recover (MTTR), with and without automation.
- **Done when:** `docs/results.md` has a before/after table.

### Phase 9: AWS deployment with Terraform, free tier only (days 26–28)
- First: create a free AWS budget alert (small threshold) and confirm the account's free-tier status.
- Terraform: VPC, subnet, security group, IAM role, EC2 instance with k3s (via user data), S3 remote state with native locking.
- Choose the plan based on my account (confirm with me before applying):
  - **Account created on or after 15 July 2025 (AWS Free plan):** free-tier eligible types include larger instances (e.g. `m7i-flex.large`), so run the fuller platform on k3s, using free-plan credits. Keep it running only while working and destroy it after.
  - **Older account still within its 12-month free tier:** only `t2.micro`/`t3.micro` (1 GB RAM) are free. Run a **slim cloud profile**: k3s + demo app + runbook engine only; the full observability stack stays local.
  - **No free tier left:** do not create billable resources. Run `terraform validate` and `terraform plan` only, and document the cloud design; the full platform stays local.
- Watch for hidden costs: public IPv4 addresses, Elastic IPs, NAT gateways (never create one), EBS volumes left behind, and data transfer. Always provide the `terraform destroy` command and confirm the bill stays at zero.
- Argo CD rebuilds the platform from Git on the cloud cluster.
- **Done when:** one `terraform apply` brings up the cloud setup and `terraform destroy` removes it cleanly, at zero cost.

### Phase 10: Postmortems, docs and demo (days 29–30)
- Three postmortems from the game days (blameless format) in `docs/postmortems/`.
- README: what it is, architecture diagram, how to run, results table (MTTD/MTTR before vs after, auto-resolved %, rollback time, agent accuracy across the three approaches), honest limitations, and a note that the whole project runs at zero cost.
- 3–5 minute demo video script: break the app live and show it heal.
- Final `docs/interview-notes.md`: likely interview questions and my answers.

**If we fall behind, cut in this order:** fewer chaos experiments → Grafana polish → smaller agent eval set → local-model comparison. **Never cut:** CI/CD, Terraform, observability, runbook safety checks.

---

## 7. Resource and cost rules

- **Zero spending** (see Section 0). Ask before anything that could cost money.
- Single-node kind cluster. Set resource requests/limits on everything.
- Short retention for Prometheus and Loki (1–2 days locally).
- Chaos Mesh only during Phase 8; remove it after.
- Run the local Ollama model only when needed; it competes with the cluster for RAM.
- Free LLM tiers have daily limits: keep prompts small and evals modest, and log tokens used per run.
- AWS: free-tier resources only, destroy when not in use, and check the billing dashboard during Phase 9.
- Never commit secrets, API keys, kubeconfigs or Terraform state. Use `.gitignore`, Sealed Secrets and environment variables. The repo is public, so this matters even more.

### Cost traps to avoid (check these every time)
- **AWS:** only free-tier-eligible resources. Never create NAT gateways, load balancers or EKS; don't leave unattached Elastic IPs, EBS volumes or snapshots behind. Public IPv4 addresses can be billed outside free-tier coverage. If the account has no free tier left, create nothing.
- **Free LLM APIs:** never enable billing on the Google AI Studio / Google Cloud project, and never add a card to Groq; that moves the account to paid tiers.
- **Claude Pro:** keep extra usage / usage credits turned off. If usage limits run out, wait for the reset.
- **GitHub:** keep the repo public; never add a payment method or raise spending limits.
- **Hosted services:** don't sign up for paid SaaS (Grafana Cloud, hosted Argo, paid tunnels, etc.); self-host the open-source versions.
- **Slack approvals:** use plain approval links that open the local approval page in my browser. Don't use Slack interactive buttons, because they need a public URL (a paid tunnel or server).
- **Docker Hub:** anonymous image pulls are rate-limited; log in with a free Docker account if pulls start failing.
- **Domains and certificates:** not needed. Use localhost and `nip.io`-style hostnames locally; no paid domain.

---

## 8. Things I'll need to provide (ask me when needed)

None of these need a credit card, except AWS sign-up itself (AWS asks for a card to verify the account; the free plan / free tier keeps usage at zero if we follow Section 7).


- GitHub account (public repo for free Actions and GHCR).
- Free API key from Groq and/or Google AI Studio (Phase 7). No credit card.
- Ollama installed locally (Phase 7, optional fallback).
- Slack free workspace + incoming webhook URL (Phase 6).
- AWS account free-tier status, credentials, and my confirmation before creating anything (Phase 9).

---

## 9. How to work with me

- **Teach as you build.** Before each phase, explain in simple words what we're building, why, and any new concepts. After each phase, add 3–5 talking points to `docs/interview-notes.md`.
- **One step at a time.** Build a component, verify it works, then move on. Show me the commands to verify things myself.
- **Keep `PROGRESS.md` updated** at the end of every work session: completed, in progress, next steps, decisions made, problems hit and how they were solved. At the start of every session, read `PROGRESS.md` and this file first.
- **When a choice comes up,** give me a recommended default (always a free one) with a one-line reason, and let me confirm. Don't stop for trivial choices; pick the standard option and note it.
- **When something errors,** explain the cause in plain words before fixing it.
- Keep code simple and readable over clever. I need to understand it.
- Ask before anything destructive, irreversible or that could cost money.
- **Commit and push every change.** After any file change, however small, make a commit with a clear title and push it to `origin main`. Scan staged files for secrets first (the repo is public).

---

## 10. Possible extensions after the month (not now)

- Terraform guardrails: plan risk reviewer + drift detector in CI.
- Software supply chain security: Cosign-signed images, SBOMs, Kyverno rejecting unsigned images (all free).
- EKS (only if I ever have budget).
- MCP security gateway ideas for broader AI-agent guardrails.
- A Claude Code skill to operate the platform ("show me last night's incidents").

---

## Start here

1. Read this file fully.
2. Summarize the project back to me in 5–6 lines so I know you understood it.
3. List anything unclear or any risks you see (especially anything that could cost money).
4. Then start Phase 0.
