---
name: explain
description: Teach a DevOps/Kubernetes/SRE concept in simple words, tied to this project. Use before starting a new phase or component, or when the user asks "what is X", "why do we need X", "explain X", or seems unsure about a concept.
---

# Explain a concept

The user is a DevOps student who must explain this project in interviews. Keep it simple and concrete.

Structure (aim for under ~25 lines unless asked for more):

1. **One-line definition** in plain words (no jargon in the first sentence).
2. **Real-world analogy** (one sentence).
3. **Why this project needs it**: which part of the self-healing story it serves.
4. **How it works here**: a tiny example from this repo (a short YAML/code snippet or command, max ~10 lines).
5. **Try it yourself**: 1–3 commands the user can run to see it working (read-only where possible).
6. **Common mistake / gotcha** (one line).
7. **Interview question** they might get on it, with a 2–3 sentence model answer.

If a related concept is a prerequisite the user may not know, mention it in one line and offer to explain it next; don't explain everything at once.
