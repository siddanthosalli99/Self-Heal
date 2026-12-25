# Progress

## Session 1 — 2026-12-21 (Phase 0)

### Done
- Installed kind, GitHub CLI, AWS CLI into `~/.local/bin` (checksums verified). Others were preinstalled. See `docs/versions.md`.
- Switched from Docker Desktop to native Docker Engine 29.10.2 (no VM, saves RAM); user in `docker` group.
- GitHub repo connected: github.com/siddanthosalli99/Self-Heal (public), initial commit pushed.
- **Verified `make up` / `make down`**: cluster Ready in ~57s, ~544 MB RAM idle; re-running `up` is a no-op; `down` leaves no containers or kube context. Phase 0 "Done when" met.
- `docs/architecture.md` (Mermaid diagram, namespaces, safety boundaries, RAM budget) and draft `docs/slos.md` (99.5% availability, 7-day window, Sloth burn-rate alerts).
- K8s walkthrough: user already knows the basics, so we did one live demo (deployment replacing a killed pod in ~4 s) and skipped the rest.
- Repo scaffold: `.gitignore`, `Makefile` (`up`/`down`/`reset`/`status`), `scripts/kind-config.yaml`, `docs/versions.md`.

### Decisions
- Repo root is this folder (`Self-Heal/`), not a nested `self-healing-platform/`. Folders from CLAUDE.md §5 get created when their phase starts, not as empty placeholders.
- kind node image pinned by digest in the Makefile.

- AWS: 80 days of free tier left on 2026-12-21 → ends ~**2027-03-11**. Only the new AWS Free plan (accounts from 15 Jul 2025, 6 months) can still have free time left in Dec 2026, so Phase 9 uses the fuller-platform option (e.g. `m7i-flex.large`, paid from credits). Phase 9 (~late Jan 2027) fits the window. Before Phase 9: check remaining credit balance in the Billing console, set a budget alert, and never upgrade to a paid plan.

### Problems hit
- `docker` CLI pointed at Docker Desktop's socket (Desktop not running) → installed docker-ce, `docker context use default`.
- Group change needed a full logout/login to take effect.

### Open / next
- Phase 1 (see Session 2).

## Session 2 — 2026-12-21 (Phase 1: demo app)

### Done
- `app/`: frontend, api, worker (FastAPI) + shared `common/app_common.py` (JSON logs, `/metrics`, probes, fault switches). One multi-stage Dockerfile, non-root uid 10001, ~257 MB images.
- `charts/demo-app`: the 3 services, Postgres 18 StatefulSet, Valkey 9 (official images, digest-pinned), limits on everything, random DB password via Helm `lookup` (nothing secret in Git).
- Makefile: `build`, `load`, `deploy`, `app`, `test`. 4 unit tests pass.
- **Verified on kind, every fault on and off:** errors (~50% 500s), latency (+2 s), memory leak (OOMKilled after ~45 s, restart clears it), db_exhaustion (30/30 connections held → orders 502, recovers when off), stall (queue 4 deep + 1 stuck in `processing`, drains when off), crash loop via Helm value (CrashLoopBackOff, old pod keeps serving, `helm rollback` fixes it). Phase 1 "Done when" met.
- Fault table: `app/README.md`. Interview notes: `docs/interview-notes.md`.

### Decisions
- Runtime faults are in memory per pod (a restart heals them); crash loop is config-only (only a rollback heals it).
- One Dockerfile + one requirements.txt for all three services (less to maintain; build arg picks the service).
- Worker uses the reliable-queue pattern (`jobs` → `processing`) so stuck jobs can be requeued in Phase 6.
- `redis` Python client against Valkey (same protocol).

### Problems hit
- Injected 500s were labelled `path="unmatched"` in metrics because they were returned before routing → fault now applied after the handler.
- A YAML comment inside a `[...]` flow list broke the Helm template → moved the comment outside the brackets.

### Open / next
- No traffic generator yet; Phase 4 will need one so error rates and latency show on dashboards.
- Phase 2: CI pipeline (lint, test, build, Trivy, push to GHCR, bump tag).

## Session 3 — 2026-12-21 (Phase 2: CI pipeline)

### Done
- `.github/workflows/ci.yml`: ruff + pytest → matrix build (frontend/api/worker) → Trivy (fail on fixable CRITICAL) → push to `ghcr.io/siddanthosalli99/demo-<svc>:<sha>` (main only) → bot commit bumps `image.tag` in `charts/demo-app/values.yaml`.
- Lint: ruff 0.17.8 with `app/ruff.toml` (E, F, B, I). Fixed 2 real findings (`raise ... from exc`). `make lint` added.
- Chart now defaults to the GHCR images; `make deploy` overrides registry/tag to keep using local kind images.
- **Verified:** first run green in ~2 min (run 50829099809), 0 fixable criticals, bot commit `c1cf928` set tag `89fc80d…`. Phase 2 "Done when" met.

### Decisions
- All actions pinned by commit SHA (trivy-action tag hijack in 2026).
- Scan before push: build with `load: true`, scan, then `docker push`.
- PRs run lint/test/build/scan but never push.

### Problems hit
- A user-level ruff config enabled extra rules locally → added a project `app/ruff.toml` so local and CI lint the same way.

### Open / next
- ~~GHCR packages private by default~~ → made public in the GitHub UI (Package settings → Change visibility); anonymous pull now returns 200 for all three. New packages start private, so repeat this for any new image name.
- After each push, run `git pull --rebase` locally: CI adds the tag-bump commit on top.
- Phase 3: Argo CD (app-of-apps) + Sealed Secrets.

## Session 4 — 2026-12-21 (Phase 3: GitOps)

### Done
- `platform/argocd/`: lean `values.yaml`, `root.yaml` (app-of-apps), `apps/` with `argocd` (self-managed), `sealed-secrets` (kube-system, GHCR image), `demo-app` (prune + selfHeal + retry).
- Makefile: `gitops` (restore sealing key → Helm-install Argo CD → apply root → print admin password), `argocd-ui` (http://localhost:8080), `seal-backup` (key → `~/.config/self-heal/sealing-key.json`, mode 600). Removed `load`/`deploy`/`app`: a Helm install by hand would be reverted by Argo CD anyway.
- The Postgres password is now `charts/demo-app/templates/postgres-sealed-secret.yaml`. The existing password was sealed, so the Postgres data survived. The Helm `lookup` secret is gone.
- kubeseal 0.41.2 installed. Versions in `docs/versions.md`.
- **Verified:** all 4 apps Synced/Healthy; demo pods now run the CI-built GHCR images (SHA `6077924`) from Git; an order goes through frontend → api → Postgres → worker (`done`); `kubectl scale deploy/api --replicas=3` reverted to 1 within ~3 s. RAM for the kind node is ~2.1 GB with Argo CD.

### Decisions
- Child apps use no sync waves: `SkipDryRunOnMissingResource` + retry handles the CRD ordering with less config.
- Sealing key backup lives outside the repo (never commit it).
- Removed the stale Helm release records for demo-app (bookkeeping only), so a `helm rollback` can't fight Argo CD.

### Problems hit
- The Sealed Secrets Helm repo moved: `bitnami-labs.github.io/sealed-secrets` returns 404, and it is now `bitnami.github.io/sealed-secrets`.
- Helm `lookup` doesn't work under Argo CD, which would have regenerated the DB password. The fix was to seal the live password before handing demo-app to Argo CD (pushed in two commits for that reason).

### Open / next
- ~~Not yet tested: fresh-cluster rebuild~~ → **verified**: `make reset && make gitops` on an empty cluster restored the same sealing key (`sealed-secrets-keyljnn6`), all 4 apps were Synced/Healthy ~2.7 min after `root` was applied, the SealedSecret decrypted, and 3 orders went to `done`. The kind node uses ~1.9 GB RAM.
- Full loop seen end to end: commit `2cf20b9` touched `app/` → CI built and scanned it → bot commit `817a140` bumped the tag → Argo CD deployed `demo-*:2cf20b9` on its own.
- `make gitops` can fail on a flaky network (connection reset fetching the chart from GitHub). It is safe to re-run.
- Local code changes now reach the cluster only via push → CI → tag bump → Argo CD (~3 min).
- Phase 4: kube-prometheus-stack + Loki/Alloy as Argo CD apps; add a traffic generator.

## Session 5 — 2026-12-21 (Phase 4: observability and SLOs)

### Done
- New Argo CD apps: `monitoring` (kube-prometheus-stack, 15 s scrapes, 2 d retention), `monitoring-config` (PodMonitor, alert rules, "Demo app" dashboard, Grafana admin SealedSecret), `loki` (single binary, 48 h retention), `alloy` (pod logs via the K8s API), `sloth` + `slos` (7-day SLOs, custom burn-rate windows). Values in `platform/monitoring/`, `platform/logging/`, `platform/slos/`.
- demo-app: `loadgen` Deployment (reuses the frontend image, ~1 req/s), postgres-exporter sidecar.
- **Verified, fault on → alert firing:** latency 81 s, errors 96 s (frontend too, plus both availability SLO burn alerts), stall 141 s (threshold since lowered 10 → 5), db_exhaustion 81 s, crash loop 86 s (via a Git commit + revert), memory leak 65 s. All Demo alerts cleared ~56 s after faults were switched off. Phase 4 "Done when" met.
- Baseline with no faults: only `Watchdog`/`InfoInhibitor` (always-on by design).
- RAM: kind node ~4.0 GB with the full stack (was ~2 GB).

### Decisions
- One alert per fault; alert names are the contract for the Phase 6 runbook engine. Every alert has a `service` label.
- kind's etcd/scheduler/controller-manager/kube-proxy scraping disabled (they bind to 127.0.0.1 and would fire TargetDown forever).
- Sloth controller in the cluster (not the CLI + committed output), so SLO changes are just a commit.
- SLO tweaks: latency threshold 250 ms (a bucket boundary), worker SLI = job success (no job-age metric).
- api/worker now log in as a non-superuser role `app` (see Problems).

### Problems hit
- **db_exhaustion blinded monitoring:** the app was a Postgres superuser, so it could take the 3 reserved slots too, and postgres-exporter couldn't connect. Fix: role `app` (normal user) created by an idempotent Argo CD Sync-hook Job (`postgres-app-role.yaml`); the leak now stops at 27/30 and the exporter (superuser) still gets in.
- That Job first failed: Kubernetes turns `$$` in container args into `$` (its escape for `$(VAR)`), breaking a Postgres `DO $$` block. Replaced with psql `\gexec`. While it was broken, the app had no rights on `orders` for ~10 min; Argo CD's sync was stuck on the failing hook and had to be terminated (`status.operationState.phase=Terminating`, same as `argocd app terminate-op`). 2 stuck jobs were requeued by hand.
- kind sometimes reports a real OOM kill as reason `Error` (exit 137). The OOM alert now matches `OOMKilled` OR exit code 137. A "memory near the limit" check was tried and dropped: 15 s scrapes made the last sample too stale.
- Flaky network on chart downloads again; retrying works.

### Open / next
- `pg_up` stayed 1 while the exporter couldn't connect: check that `DemoPostgresDown` really fires during the Phase 8 "database down" experiment.
- Grafana dashboard not reviewed by eye yet: `kubectl -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80`, user `admin`, password: `kubectl -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d`.
- Prometheus has no persistent volume: metrics reset if its pod restarts (fine locally).
- Phase 5: Argo Rollouts canary with a Prometheus AnalysisTemplate.

## Session 6 — 2026-12-21 (Phase 5: canary deploys)

### Done
- `argo-rollouts` Argo CD app (chart 2.44.2, controller only). frontend/api/worker are now canary Rollouts (`charts/demo-app/templates/apps.yaml`): 50% for `canary.pauseSeconds` (120), background analysis from step 1.
- `canary-analysis.yaml`: AnalysisTemplate `canary-health`, error rate < 5% and p95 < 1 s, every 30 s, abort after 2 failures, **canary pods only** (pod-template hash arg).
- New fault `faultsOnStart` (env `FAULTS_ON_START`) to ship a "bad release" via Git; unit test added.
- **Verified:** a good release passed the canary and reached 100% in ~2 min 10 s; a broken frontend (`faultsOnStart: errors`) was aborted ~90 s after the canary started, with no human involved (`docs/results.md`). Phase 5 "Done when" met.

### Decisions
- No service mesh: traffic split = pod ratio behind one Service (coarse, zero extra components).
- All three services are Rollouts (they share one image tag, so a bad build hits all of them).
- Bad releases in Git get a revert commit after the abort; Git stays the source of truth.

### Problems hit
- First sync deleted the old Deployments before the Rollout CRD existed → ~1–2 min demo-app downtime (one-time).
- Argo CD sync got stuck retrying an old revision again → `operationState.phase=Terminating`, then it synced the latest.
- **Broken release passed analysis:** loadgen and frontend → api reused one keep-alive connection, and Services balance per connection, so the canary pod got no traffic. Fix: `Connection: close` in both clients.
- **Healthy canary rolled back:** a service-wide error rate included the broken stable pod's errors. Fix: queries filter `pod=~"<svc>-<hash>-.*"`. The aborted rollout had to be retried (`status.abort=false`, same as `kubectl argo rollouts retry`).
- Flaky network on the argo-rollouts chart download again; a hard refresh fixed it.

### Open / next
- Optional: install the `kubectl argo rollouts` plugin for a nicer view (`kubectl -n demo get rollouts,analysisruns` works without it).
- Worker canary check is weak (almost no HTTP); revisit if needed.
- Phase 6: runbook engine (Alertmanager webhook, YAML runbooks, safety checks, Slack approvals). A failed canary could later trigger a "revert commit" runbook.

## Session 7 — 2026-12-21 (Phase 6: runbook engine)

### Done
- `remediation/engine/` (FastAPI + Kubernetes client): Alertmanager webhook → `rules.yaml` → safety checks → run (low risk) or approval link (medium/high) → verify the alert stays clear 60 s → undo when possible / escalate. Append-only audit log on a PVC + stdout. 16 unit tests against a fake cluster (`make test`).
- 4 YAML runbooks in `remediation/runbooks/`: restart-service, restart-worker-requeue, scale-up (bounded, undoable), abort-rollout. Catalog and checks: `docs/runbooks.md`.
- `charts/runbook-engine` + Argo CD app `runbook-engine` (namespace `remediation`); RBAC: get/patch Rollouts + patch rollouts/status in `demo`, nothing else.
- Own CI workflow `.github/workflows/engine.yml` (ruff, pytest, build, Trivy, GHCR, tag bump). The new GHCR package was pullable anonymously right away (linked to the public repo), no manual visibility change needed this time.
- Alertmanager routes `Demo*` alerts to the engine (`platform/monitoring/values.yaml`), group_wait 10 s, repeat 15 min.
- `make approvals` (port-forward to http://localhost:8090) and `make audit`.
- **Verified live:** errors, stall, latency fixed with no human (~2 min 40 s fault → fixed); crash-looping release aborted after one approval click. Phase 6 "Done when" met. Numbers in `docs/results.md`.

### Decisions
- Argo CD ignores `/spec/replicas` and `/spec/restartAt` on Rollouts, so self-heal doesn't revert the engine's fixes. Abort writes `status` only.
- The webhook is a hint only: the engine re-checks `ALERTS{...}` in Prometheus before acting (no forged-alert actions, no NetworkPolicy needed).
- Cooldowns/rate limit rebuilt from the audit log at startup; pending approvals are in memory and die with the pod (safe direction).
- Requeue before restarting the worker (the hung job is in the old process's memory, not in `processing`).
- OOMKilled and PostgresDown have no runbook (kubelet already restarts; DB down needs a human).

### Problems hit
- A test hung: the failed-verify test used the real 300 s timeout → the test now uses a copy of the runbook with timeout 0.
- After the engine patched api/worker, Argo CD showed them OutOfSync: the API server's default `protocol: TCP` on the container port showed up as a diff. Fix: write `protocol: TCP` in the chart.
- The first approval link expired before it was clicked; Alertmanager's 15-min re-send produced a new one, which worked.
- **db_exhaustion test found 3 bugs** (all fixed, regression tests added):
  1. The rule "alert on postgres → fix api" checked Prometheus for the alert under `service=api`, so it always blocked itself. Now check/verify use the alert's own label and the action uses the target.
  2. Argo Rollouts' restart (`spec.restartAt`) refuses when 0 pods are available (`canRestart:0`), so an unready pod was never replaced. Now the engine deletes the pods when none are available (RBAC `deletecollection` on pods in `demo`).
  3. Two alerts in the same second both passed the rate limit (7 actions vs limit 6). `run()` now re-counts under the lock.
  The failed attempt did show the safety net working: verify timed out after 5 min and both fixes escalated "Needs a human".
- Restart downtime measured: ~7 s per restart with 1 replica (`docs/results.md`).

### Open / next
- ~~Slack webhook~~ → **done 2026-12-22**: free workspace "Self Heal Lab", channel `#incidents`, webhook sealed with `make slack-seal` (URL never in chat or on a command line), committed as `charts/runbook-engine/templates/slack-sealed-secret.yaml`. The engine reads it at startup, so after re-sealing, delete the engine pod.
- ~~db_exhaustion rerun~~ → **verified 2026-12-22**: alert 01:02:13 → api pod deleted and recreated the same second → verified 01:03:43, no human.
- `scale-up` is tested in unit tests only (no rule maps to it); the Phase 7 agent can choose it.
- Phase 7: AI triage agent. Add an engine endpoint around `Engine.propose()` so the agent only sends a runbook ID + service and gets the same checks.

## Session 8 — 2026-12-22 (Phase 7: AI triage agent, in progress)

### Done
- `triage-agent/` (FastAPI): read-only evidence (`tools/evidence.py`: fixed PromQL over all demo services, Loki warnings/errors/slow requests collapsed into counts, pods/events with age, rollout status, last GitHub commits) → one call to any OpenAI-compatible model (`providers/llm.py`) → JSON validated against the runbook allowlist → fallback chain → rules (`providers/rules.py`). 11 unit tests.
- Engine asks the agent first (`TRIAGE_URL`). Same pick as `rules.yaml` → normal path; different pick → **always approval**; "none"/error/garbage → `rules.yaml`. Diagnosis posted to Slack with links/markup stripped. Engine tests: 26 → 37 total with the agent's.
- Chart `charts/triage-agent` (RBAC get/list only, verified `can-i delete pods` = no), Argo CD app, CI workflow. Groq key as SealedSecret (`make groq-seal`), `.env` for local evals (gitignored).
- Ollama in Docker: `make ollama-up` / `make ollama-down` (qwen2.5:3b, 4 GB cap, 127.0.0.1 only).
- Eval: 9 scenarios recorded from live faults (`evals/capture.py`, evidence in `evals/evidence/`), runner `evals/run.py`. **Run 1 (prompt v1):** Groq 56% right fix / 89% root cause, 1.1 s; Ollama 22% / 52%, 13 s, 11/27 answers rejected by the allowlist; rules 78% / 0%. Raw: `evals/results/2026-12-22-prompt-v1.*`.

### Decisions
- Deterministic evidence + one LLM call per incident (not a multi-step tool loop): fits free-tier quotas and small local models.
- Groq model `openai/gpt-oss-120b` (`llama-3.3-70b-versatile` no longer offered). Free tier seen: 100 requests/day, 8,000 tokens/min. In-cluster cap 30 calls/day.
- Root-cause score is a keyword match: crude, stated as such.

### Problems hit
- Host `fs.inotify.max_user_instances` was 128 → "too many open files" in log streams, which the model then blamed. Fixed with sysctl 512 (persisted in `/etc/sysctl.d/99-kind.conf` if you ran the second command).
- Captures: one picked up the previous fault's alert (script now waits for a clean start); deleting all evidence removed the folder (script now creates it); an agent redeploy and an api restart killed two captures (re-recorded).
- One Groq `400 Bad Request` live; fallback to rules worked. Errors now keep the provider's reason.
- Run 1 failures: Groq blamed api for frontend-only errors (stale api probe events + api error_ratio missing instead of 0). Ollama followed the log injection 3/3 (scale-up worker) — would have needed human approval, since it differs from rules.yaml.

### Done (resumed same day)
- Eval run 2 (prompt v2): Groq 67% right fix / 89% root cause; local 3B 26% / 44%; rules 78%. Rules alone applied 6 wrong fixes on their own; rules + Groq 0 (disagreements go to a human). Full tables in `docs/results.md`.
- Engine: rejecting an AI suggestion now runs the rules.yaml fix instead (found by the eval: before, a rejected wrong AI pick meant no fix at all). 28 engine tests.
- Live end-to-end check passed: api errors → frontend alert went to approval (AI: restart api), api alert fixed by rules after Groq said "none", fault → verified 3 min 47 s, no human.
- `docs/results.md`, `docs/interview-notes.md` (Phase 7) written. Ollama stopped (`make ollama-up` to start again).
- **Phase 7 "Done when" met:** `docs/results.md` has measured accuracy for free cloud model vs local model vs rules.

### Open / next
- Healthy services now print `error_ratio = 0`; the recorded evidence predates it. Re-record `errors-frontend` and `injection-frontend` some day to measure whether that fixes Groq's "blame the api" miss (costs ~6 Groq calls).
- Not covered: crash-loop / bad-canary scenario (needs a bad commit + revert).
- Groq picks "none" for some clear cases (api errors); rules cover it, but a confidence threshold or a "none needs a reason" rule could be tried.
- Phase 8: Chaos Mesh game days (MTTD/MTTR with and without automation). Also check that `DemoPostgresDown` really fires.

## Session 9 — 2026-12-22 (Phase 8: chaos testing and game days)

### Done
- Chaos Mesh 2.8.10 through Argo CD, `demo` namespace only, no dashboard. Four experiments with hypotheses in `platform/chaos/experiments/`; `platform/chaos/gameday.py` measures MTTD/MTTR (`--manual` = alerts silenced).
- Before/after table in `docs/results.md`. Automation decided 1 of 4 experiments (network delay: never recovered → 85 s). Kubernetes alone fixed pod kill (12 s) and CPU stress (~65 s). **Phase 8 "Done when" met.**
- `DemoPostgresDown` checked at last: it did not fire, now fixed (`absent(pg_up)`) and verified (75–85 s).
- Chaos Mesh uninstalled again; its Argo CD app is parked in `platform/chaos/` (README says how to reinstall).

### Decisions
- "Without automation" = Alertmanager silence, not the engine's `dryRun` (a dry run still uses up cooldowns).
- MTTR is measured by a user probe, not by the alert clearing.
- Results that contradicted a hypothesis are kept as they are.

### Problems hit
- `kubectl exec` leaves the remote process running when killed: 4 probes piled up and OOM-killed loadgen. The probe now exits when stdin closes. The CPU runs it affected were redone.
- First CPU stress (4 workers) was too weak to be a fair test → 16 workers (still capped by the container's CPU limit).
- Back-to-back experiments mislead the AI: it reads 15 min of events, so leave 15 min between runs.
- `DemoContainerOOMKilled` also fires on a liveness SIGKILL (exit 137); wording corrected, name kept.

### Open / next
- ~~Design gap: AI disagrees with `rules.yaml` and nobody clicks → no fix~~ → **done 2026-12-22**: on expiry the engine runs the rules fix if the alert is still firing (32 engine tests). Not yet seen live: it needs an AI disagreement left unanswered for 15 min.
- Phase 9: AWS with Terraform. First: budget alert and remaining free-plan credits.

## Session 10 — 2026-12-22 (Phase 9: AWS with Terraform)

### Done
- `infra/terraform/bootstrap` (budget alert, S3 state bucket) and `infra/terraform/cluster` (VPC, subnet, security group, IAM role, EC2 + k3s). How to use it: `infra/terraform/README.md`.
- Makefile: `cloud-test`, `cloud-bootstrap`, `cloud-up`, `cloud-connect`, `cloud-down`, `cloud-leftovers`. Existing targets work on the cloud cluster with `CTX=self-heal-cloud`.
- `make cloud-test` passes: both folders validate, 2 mocked tests cover the cost and security guards.

### Decisions
- Access through SSM instead of SSH or an open port 6443: no inbound rules, no key to lose, works when the home IP changes.
- `aws login` (temporary credentials) instead of access keys.
- The instance deletes itself after 8 hours, in case `make cloud-down` is forgotten.
- Argo CD is installed from the laptop with the same `make gitops`, so the sealing key never goes into user data or state.

### Verified on AWS
- Account: Free plan, $135.83 credits on 2026-12-22, expires **2027-03-08** (corrects the ~03-11 estimate above). `m7i-flex.large` is free-tier eligible.
- Bootstrap applied (4 resources), cluster applied (11), all 13 Argo CD apps healthy, orders processed, a latency fault healed with no human, cluster destroyed, no leftovers. Numbers in `docs/results.md`. **Phase 9 "Done when" met.**
- **Still in AWS on purpose:** the budget `self-heal-usage` and the state bucket (a few KB).

### Problems hit
- `make gitops` failed once on a connection reset while downloading the Argo CD chart (known flaky network). Re-running worked.
- One SSM session failed with `EOF` while the node was busy starting; later ones worked.
- The AI blamed a startup event ("secret postgres not found") that had already resolved. The rules fixed the fault.

### Open / next
- AWS sign-in is the root user: turn on MFA, and consider a separate admin user.
- `aws login` also installed 28 AWS skills, an AWS MCP server and an auto-update hook in the user-level Claude Code config. Optional, not used by this project.
- Idea: give the AI only recent or unresolved events, since old ones have now misled it in Phases 8 and 9.
- Phase 10: postmortems, README, demo script.

## Session 11 — 2026-12-22 (Phase 10: postmortems, docs and demo)

### Done
- Three blameless postmortems in `docs/postmortems/`: unanswered AI approval, silent database alert, CPU starvation reported as OOM. Times come from the engine's audit log and `platform/chaos/results.jsonl`.
- `README.md` (results first, limitations included), `docs/demo-script.md` (under 5 minutes), final interview sheet at the end of `docs/interview-notes.md`.
- `docs/results.md`: 9 of 11 failure types recover without a human (82%).
- Demo rehearsed live: API latency fault → alert at 1:34 → API restarted at 1:39 → page fast again by 1:50, verified at 3:39, no human. For the frontend alert the AI pointed at the API, so that one went to approval.

### Decisions
- **Automatic postmortem pull requests are not built.** Phase 10 only asks for written postmortems, and the feature would need GitHub write access from the cluster. `CLAUDE.md` and `docs/architecture.md` no longer claim it.
- The canary rollback is not in the live demo: it needs a broken commit and a revert.

### Open / next
- Record the demo video and link it in the README.
- README quick start for other people (own passwords, no sealing key) is written but not tested on a second machine.
- Open postmortem actions: rename `DemoContainerOOMKilled`, add CPU throttling to the evidence, avoid a frontend restart when the database is down.
- AWS: turn on MFA for the root user. The Free plan expires 2027-03-08.

### Later the same day: two known gaps
- **Stale evidence:** the agent leaves out resolved warnings, lifetime restart counts and old exit codes. Groq on the same recordings: 10/18 right fixes, was 18/27. No overall improvement measured; it no longer blames the api in `errors-frontend`.
- **Unanswered approval, live:** Alertmanager's 15-min re-send beat the 15-min expiry by 3 s. Approvals now expire after 12 min, with a test guarding the gap (33 engine tests).
- **Still open:** seeing the fallback make the repair itself. Two repeat runs were invalid (the AI agreed; the api was in cooldown from the previous run). Before a retry, wait until all alerts are clear and 10 min have passed since the last restart.
- Learned: a sleeping laptop pauses the approval timer. Groq's free quota was nearly used up on this day.

## Session 12 — 2026-12-22 and 2026-12-23 (live end-to-end test, fixes, full check)

### Done
- Real faults on the kind cluster, three runs each, full path from broken app to verified recovery. Report: `docs/live-test-report.md`. Raw evidence and scripts: `docs/test-evidence/`.
- **15 of 15 runs of the five runtime faults healed with no human.** The crash loop never does (0 of 3): its fix needs a click, by design.
- 16 bugs found and fixed, listed in the report with how each was retested. The ones that mattered most:
  - A blocked AI suggestion dropped the alert, so the API stayed broken for 40 minutes. Now the `rules.yaml` fix is tried.
  - `RespectIgnoreDifferences` made Argo CD report "synced" while it kept the old API and worker images, since phase 6. Removed.
  - Three faults at once: the engine waited 12 minutes for a click on an AI suggestion whose fix had already run. It now ends that wait early (`124ac62`). Failed at 600 s before, healed in 382 s after.
  - With Valkey down, the API hung for up to a minute instead of failing in 3 s: redis-py retries 10 times on its own (`e57cd38`).
- First live proof that an unanswered AI suggestion runs the rules fix.
- AI eval repeated without the fault names in the logs: right fix 56%, right root cause 93% (keyword check).
- README, results and interview notes corrected to what was measured.
- Phases 0–10 checked again (section 10 of the report). A broken release still rolls back by itself after the canary change.

### Decisions
- An unanswered high-risk approval still does nothing. It is now logged and reported in Slack.
- No runbook was changed to get a pass, and the approval gate was not bypassed to test the undo.

### Open / next
- Not proven live: undo of a failed `scale-up`, and the engine's behaviour while Prometheus is down (unit tests only).
- `make down` / `make up` from nothing was not repeated: it would delete the cluster and the audit log.
- Record the demo video and link it in the README.
- With one replica each restart costs a few seconds of downtime. Two replicas would fix that, for about 64 MiB each.

## Session 13 — 2026-12-24 (the demo gets the search for the real cause)

### Done
- Branch `demo-dependency-rules`: the demo's healthy frontend is no longer restarted when only the api is broken. It uses the same steps as services that opted in. `DEMO` in `remediation/engine/protect.py` says that the frontend needs the api.
- 113 engine tests, 5 of them new. Both live tests pass on the branch: only the api was restarted (`docs/results.md`, last section).
- Demo script changed: the frontend's alert no longer asks for an approval in the latency demo.

### Decisions
- Tested before the merge by pausing Argo CD for the engine's app and swapping its image. Everything was put back.
- `api needs postgres` is not declared. It would add 20 s to every repair of the api.

### Open / next
- ~~The merge of this branch~~ → merged the same day (pull request 2).

## Session 14 — 2026-12-24 (last check before the video)

### Done
- Full scan of all phases: Git history for secrets (71 hits: 68 image tags, 3 encrypted SealedSecrets), workflows, Python and Debian packages of our images (nothing with a fix available), Terraform, charts, code, docs.
- **Fixed, security:**
  - Any pod without a fence could reach the engine, the AI agent, the demo's fault switches and Valkey (no password). Network policies now allow only who needs it. Launchpad's own services were already fenced.
  - Postgres and Valkey ran with root rights. Now they run as their own user, without extra rights. The data was kept.
  - Valkey's base image had 4 known holes in BusyBox. The new one has none.
  - kind opened ports 80 and 443 to the whole Wi-Fi. `scripts/kind-config.yaml` now says this laptop only.
- **Fixed, bugs:**
  - A strange character in an approval token crashed the approval page.
  - One odd log line (a number, or `"status": "done"`) made the AI agent lose all log evidence. That matters for Launchpad's services.
  - Three workflows push their tag bump to `main`. If two finished at once, one deploy was lost. They try again now.
  - The shop showed a raw Python dict. Now: "Orders: 171,999 done, 0 waiting".
- **Verified live on the new version:** a good release passed the canary (3 of 3). Latency: alert 85 s, usable 113 s, verified 222 s. Stuck worker: 85, 106 and 202 s. No clicks. Launchpad's healer saw the api's alert and left it alone. 24 of 24 apps healthy. 144 unit tests.

### Open / next
- Record the video. Leave 15 minutes after the last fault, and don't push right before.
- The port change needs a new cluster (`make down`, `make up`), so today's cluster still listens on all addresses. Launchpad's network policy limits Traefik to this laptop. Not tested on a new cluster.
- Postgres' image still has the BusyBox holes and one in Kerberos: there is no newer image yet. The database doesn't use the affected tools.
- ~~Launchpad's healer runs from the branch `launchpad-healing`, which doesn't have these fixes.~~ → `main` merged into it on 2026-12-25, after the videos (session 17).

## Session 15 — 2026-12-25 (demo video, recorded by script)

### Done
- Captioned demo video, 3 min 38 s, 1080p, no voice: `~/Videos/Self-Heal/self-heal-demo.mp4` plus `.srt` (not in Git). Nine steps: idea, CI and Argo CD, healthy shop, break it, alert and AI diagnosis, repaired and verified, bad release rolled back, AWS, results.
- Live runs in the video: latency fault, alert at 92 s, fix at 105 s, page fast at 120 s, verified at 225 s (AI and rules agreed). Bad release `0097f7f` aborted 95 s after its canary started, reverted in `92accab`. A manual `kubectl scale` was undone by Argo CD within 4 s.
- The AWS part shows the Terraform code, the offline `make cloud-test` and the recorded results of 2026-12-22. Nothing was created on AWS.

### Problems hit
- First take: Groq answered with `"runbook": null` instead of `"none"`. The agent rejected the answer and the rules made the repair. Safe, but the AI's diagnosis was lost.

### Open / next
- ~~Treat a `null` runbook from the model as `"none"`, with a test.~~ → done the same day. An existing test had asked for the refusal; it now checks an empty string instead.
- Upload the video and link it in the README.

## Session 16 — 2026-12-25 (demo video v2, with live Slack and live AWS)

### Done
- Second demo video, 5 min, 1080p, 56 captions, no voice: `~/Videos/Self-Heal/self-heal-demo-v2.mp4` plus `.srt` (not in Git). Ten steps, all recorded again: Slack messages arrive live, a risky fix is approved through the Slack link, and AWS is created, used and destroyed on camera.
- Latency fault: alert at 89 s, diagnosis in Slack at 100 s, fix at 109 s, page fast at 123 s, "alert cleared" in Slack at 221 s (AI and rules agreed).
- Bad release `4ffa4a2` aborted 95 s after its canary started, reverted in `bc16ebb`. Crashing release `adb1eff`: approval asked in Slack at 140 s, approved at 152 s, alert cleared at 333 s, reverted in `90847b6`.
- AWS: 11 resources in 35 s, 13 of 13 apps healthy 7 min 7 s after `make gitops`, all 11 destroyed, nothing left over.

### Problems hit
- In the first Slack take the AI suggested scale-up and the rules said restart, so the engine waited for a click. Rejecting it through the link ran the restart, as designed.
- The first AWS server ran about 50 min without a usable tunnel and was destroyed. The recording script restarted `make cloud-connect` in a loop, which rewrites the kubeconfig each time. Probable cause, not proven: `kubectl` read a half-written file and waited for input. Fetching the kubeconfig once and checking that it is complete worked at the first try.
- Credits used: about $0.15 by estimate (two servers, about 60 min together). The Free plan showed $135.81 before the runs.

### Open / next
- Upload the video and link it in the README.

## Session 17 — 2026-12-25 (Launchpad's healer updated)

### Done
- `launchpad-healing` fast-forwarded to `main` (28 commits). Launchpad's healer now runs engine `12fb501`, with the fixes of session 14 and its own network policy. CI green, 24 of 24 apps healthy, audit log kept (507 lines).
- **Verified live:** `monitoring` (where alerts come from) and `launchpad` reach the healer, the demo's namespace doesn't. No real alert was sent through the new version.

### Open / next
- CI put its own tag commit on the branch (`4ac7acf`), so the next merge from `main` can conflict on `image.tag` in `charts/runbook-engine/values.yaml`. Moving Launchpad to `main` would end that.
- ~~`ServiceErrorBudgetBurn` was already firing for Launchpad's `orders` and `invoices` before the update (6-hour error rate 16% and 8%).~~ → cause found the same day, nothing to fix: the `errors` fault was switched on in `orders` while the Launchpad video was recorded (13:48 and 14:03 IST). All 585 failures of `orders` are in those two bursts; `invoices` failed 201 times only because it calls `orders`. The healer repaired `orders` both times and left `invoices` alone.
- That alert looks back 6 hours and 3 days, so it stays on for about 6 hours after a fault test (expected to clear around 20:05 IST), and a short new test within 3 days can set it off again.
- Upload the video and link it in the README.
