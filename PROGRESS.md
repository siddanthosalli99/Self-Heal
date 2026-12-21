# Progress

## Session 1 — 2026-12-21 (Phase 0)

### Done
- Installed kind, GitHub CLI, AWS CLI into `~/.local/bin` (checksums verified). Others were preinstalled. See `docs/versions.md`.
- Switched from Docker Desktop to native Docker Engine 29.10.2 (no VM, saves RAM); user in `docker` group.
- GitHub repo connected: github.com/siddanthosalli99/Self-Heal (public), initial commit pushed.
- **Verified `make up` / `make down`**: cluster Ready in ~57s, ~544 MB RAM idle; re-running `up` is a no-op; `down` leaves no containers or kube context. Phase 0 "Done when" met.
- Repo scaffold: `.gitignore`, `Makefile` (`up`/`down`/`reset`/`status`), `scripts/kind-config.yaml`, `docs/versions.md`.

### Decisions
- Repo root is this folder (`Self-Heal/`), not a nested `self-healing-platform/`. Folders from CLAUDE.md §5 get created when their phase starts, not as empty placeholders.
- kind node image pinned by digest in the Makefile.

### Problems hit
- `docker` CLI pointed at Docker Desktop's socket (Desktop not running) → installed docker-ce, `docker context use default`.
- Group change needed a full logout/login to take effect.

### Open / next
- AWS free-tier status (account creation date) — needed for Phase 9 plan.
- K8s concepts walkthrough, `docs/architecture.md`, draft SLOs (rest of Phase 0).
