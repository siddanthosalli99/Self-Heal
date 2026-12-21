---
name: session-end
description: Wrap up a work session by updating PROGRESS.md. Use when the user says "wrap up", "end session", "update progress", "that's it for today", or before a long break.
---

# Session end

Update `PROGRESS.md` (create it if missing) using this structure. Keep it short and factual; newest session on top.

```markdown
## Session YYYY-MM-DD — Phase N (day X of 30)

**Completed**
- ...

**In progress**
- ...

**Next steps**
1. ...

**Decisions made** (with one-line reason)
- ...

**Problems hit → how solved**
- ...
```

Then:
1. If a phase finished in this session, run the `interview-notes` skill for it.
2. If any tool or chart version was added or changed, make sure `docs/versions.md` is updated (`pin-version` skill).
3. Cost check: list anything still running that could cost money (AWS resources, anything outside the laptop). If Phase 9 resources exist, print the exact `terraform destroy` command.
4. RAM check: suggest `make down` or scaling down heavy components (Ollama, Chaos Mesh) if they aren't needed until next session.
5. Show the user `git status --short` and suggest a commit message. Do not commit unless the user asks.
