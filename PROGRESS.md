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
