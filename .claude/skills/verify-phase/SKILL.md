---
name: verify-phase
description: Check whether a project phase meets its "Done when" criteria from CLAUDE.md, with real commands. Use when the user asks "is phase N done?", "verify", "check everything works", or before marking a phase complete in PROGRESS.md.
---

# Verify a phase

1. Read the phase's **Done when** line and bullet list in `CLAUDE.md` Section 6.
2. Turn each requirement into a concrete check that produces evidence, e.g.:
   - Phase 0: `make down && make up`, `kubectl get nodes` Ready, `make down` leaves no `kind get clusters` entry
   - Phase 1: every pod Ready; `/metrics`, liveness, readiness respond; each fault switch on → visible effect → off → recovered
   - Phase 2: latest Actions run green, Trivy step ran, image in GHCR tagged with the commit SHA
   - Phase 3: `kubectl` drift is reverted by Argo CD (self-heal), all Applications Synced/Healthy, no plain Secrets in Git (`git grep -n "kind: Secret"`)
   - Phase 4: trigger each fault → correct alert fires in Alertmanager → visible in Grafana
   - Phase 5: broken image → rollout aborted and rolled back with no manual step
   - Phase 6–7: run the scenarios; check audit log entries, approval waits, verify/undo behaviour
   - Phase 8–10: numbers present in `docs/results.md`; Terraform apply/destroy clean; docs complete
3. Run the checks (read-only or reversible ones directly; ask before anything destructive or costly).
4. Report a checklist:

```
Phase N verification
[PASS] requirement — evidence (command + key output line)
[FAIL] requirement — what's wrong, suggested fix
[SKIP] requirement — why (e.g. needs user action)
```

5. Also give the user the commands so they can re-run the checks themselves.
6. Only if everything passes, offer to mark the phase complete in `PROGRESS.md` and run `interview-notes`.
