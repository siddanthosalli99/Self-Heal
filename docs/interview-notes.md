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

## Phase 2: CI pipeline

**What I built**
- One GitHub Actions workflow (`.github/workflows/ci.yml`): ruff lint + pytest → build 3 images in parallel (matrix) → Trivy scan → push to GHCR tagged with the commit SHA → a bot commit writes that SHA into the Helm chart's `values.yaml`.
- First run took ~2 minutes end to end; Trivy found 0 fixable critical CVEs in all three images.

**Talking points**
- **Scan before push.** The image is built and loaded on the runner, scanned, and only pushed if it passes. A vulnerable image never reaches the registry, so nothing can deploy it.
- **Commit-SHA tags, not `latest`.** Every image maps to exactly one commit, so a rollback means "go back to the previous SHA", and the cluster never silently picks up a different image under the same tag.
- **The tag bump is the bridge to GitOps.** CI doesn't touch the cluster; it only changes Git. In Phase 3 Argo CD sees the new SHA in `values.yaml` and deploys it. CI has no cluster credentials at all.
- **Actions pinned by commit SHA.** In 2026 attackers re-pointed trivy-action's version tags at malicious code. A tag can be moved; a SHA can't. Least privilege too: the default token is read-only, and only the jobs that need it get `packages: write` or `contents: write`.
- **Speed:** path filters (only `app/**` changes run it), pip cache, and Docker layer cache in the GitHub Actions cache.

**Likely questions**
- Q: Why `ignore-unfixed`?
  A: A CVE with no patched version can't be fixed by me, so failing on it would block every build forever and teach people to ignore the gate. I fail on fixable criticals, which I can act on (bump the base image or package).
- Q: Can the bot commit trigger CI again in a loop?
  A: No. Pushes made with `GITHUB_TOKEN` don't trigger workflows, and the path filter ignores `charts/` anyway.

**Limitations**
- Only CRITICAL fails the build; HIGH is visible in the log but doesn't block. No image signing or SBOM yet (listed as a later extension).
