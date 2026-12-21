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

### Problems hit
- `docker` CLI pointed at Docker Desktop's socket (Desktop not running) → installed docker-ce, `docker context use default`.
- Group change needed a full logout/login to take effect.

### Open / next
- AWS free-tier status (account creation date) — needed for Phase 9 plan.
- Then Phase 1: demo app.
