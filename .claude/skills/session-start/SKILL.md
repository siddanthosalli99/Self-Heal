---
name: session-start
description: Start a work session on the self-healing platform. Use at the beginning of every session, or when the user says "let's continue", "where were we", "resume", or "what's next".
---

# Session start

1. Read `CLAUDE.md` fully, then `PROGRESS.md` (if it exists).
2. Check the real state, don't trust the log blindly:
   - `git status --short` and `git log --oneline -5`
   - `kind get clusters` and, if a cluster exists, `kubectl get nodes` and `kubectl get pods -A --field-selector=status.phase!=Running` (non-running pods only)
   - `free -h` (RAM is tight on 16 GB; warn if under ~3 GB available)
3. Report to the user in at most 8 lines:
   - Current phase and day (of the 30-day plan)
   - What was finished last session
   - Anything broken or out of sync between `PROGRESS.md` and reality
   - The next 1–3 steps, with a recommended first step
4. If any AWS resources might be running (Phase 9), remind the user to check with
   `terraform -chdir=infra/terraform state list` and the billing dashboard.

Do not start building until the user confirms the next step.
