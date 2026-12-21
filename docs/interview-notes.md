# Interview notes

## Phase 1: Demo app

**What I built (30-second version):** A three-service Python app (frontend, API, worker) on Postgres and Valkey that I can break on purpose. Every service exposes Prometheus metrics, liveness/readiness probes and JSON logs, and has fault switches for latency, errors, memory leak, DB connection exhaustion, queue backlog and crash loop. It's the patient the platform has to heal.

**Talking points**
- Faults are in-memory per pod, so a restart clears them, which is how a real memory leak behaves. The crash loop comes from config instead, so restarting doesn't help and only a rollback does. That gives the runbook engine different problems that need different fixes.
- The worker uses the reliable-queue pattern (`BLMOVE jobs → processing`): a job that hangs stays visible in `processing` instead of being lost, which is what the "requeue stuck jobs" runbook needs.
- Liveness only checks the process itself and readiness checks dependencies. The frontend's readiness deliberately doesn't check the API, so one outage doesn't cascade into two.
- Hardened images: multi-stage build, digest-pinned base, uid 10001, read-only root filesystem, all capabilities dropped. One Dockerfile builds all three services.
- Memory limit 256 Mi: the leak fault reaches it in about 45 s and the kubelet OOM-kills the container. I verified this on kind.

**Likely questions**
- Q: Why Valkey and not Redis?
  A: Redis changed its license in 2024, and Valkey is the Linux Foundation fork that stays open source and speaks the same protocol. So I use the standard `redis` Python client against it.
- Q: Why not Bitnami charts for Postgres?
  A: Bitnami cut back its free catalog in 2025 and installs started breaking. I wrote a small StatefulSet with the official `postgres` image instead. It's about 50 lines and I understand all of it.
- Q: How did you handle the database password without committing it?
  A: The chart generates a random password the first time and uses Helm `lookup` to keep it on upgrades, so Git has no secret. In Phase 3 I replace that with a Sealed Secret.
- Q: A problem you hit?
  A: My first error fault returned the 500 before routing ran, so the metric's path label said "unmatched" and a per-route alert would have missed it. I moved the injection after the handler, and now the errors count against the real route.

**What I'd do differently / limitations**
- The API opens a new DB connection per request (no pool). That's fine at demo traffic but would be the first thing to change under load.
- Fault toggles are unauthenticated. That's acceptable because they're only reachable inside the cluster or through port-forward, but a real system would never expose them.
