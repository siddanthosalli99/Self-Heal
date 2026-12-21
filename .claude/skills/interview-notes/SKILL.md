---
name: interview-notes
description: Add interview talking points for a finished phase or component to docs/interview-notes.md. Use when a phase is completed, or when the user says "add interview notes" or "how would I explain this in an interview".
---

# Interview notes

Append a section to `docs/interview-notes.md` (create it if missing):

```markdown
## Phase N: <name>

**What I built (30-second version):** ...

**Talking points**
- <3–5 bullets: what, why this choice over alternatives, a trade-off, a number if measured>

**Likely questions**
- Q: ...
  A: ... (2–4 sentences, first person, honest)

**What I'd do differently / limitations**
- ...
```

Rules:
- Write in the user's voice ("I chose X because...").
- Use real details from this repo: actual tool names, versions, numbers from `docs/results.md`. Never invent metrics.
- Include at least one "why not the alternative?" answer (e.g. "why kind, not minikube?", "why Argo CD, not Flux?").
- Include one question about a problem that was hit and how it was solved (check `PROGRESS.md`).
- Keep each phase section under ~40 lines.
