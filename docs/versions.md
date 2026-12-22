# Pinned versions

Recorded at install time (2026-12-21). Bump deliberately and note why.

## CLI tools (laptop)

| Tool | Version | Install method |
|---|---|---|
| Docker Engine + CLI | 29.10.2 | apt, official Docker repo (docker-ce, containerd.io); Docker Desktop not used |
| kubectl | v1.36.3 | preinstalled |
| kind | v0.33.0 | official binary → `~/.local/bin`, sha256 verified |
| Helm | v3.21.3 | preinstalled |
| Terraform | v1.16.1 | preinstalled |
| AWS CLI | 2.44.5 | official installer, user-local (`~/.local/aws-cli`) |
| GitHub CLI | 2.108.0 | official tarball → `~/.local/bin`, sha256 verified |
| Python | 3.14.4 | system |
| GNU Make | 4.4.1 | system |
| kubeseal | 0.41.2 | official release tarball → `~/.local/bin`, sha256 verified |
| jq | system | apt (used by `make seal-backup`) |

## Cluster

| Component | Version |
|---|---|
| kind node image | `kindest/node:v1.37.0@sha256:a1ed56cf…` (kind v0.33.0 default) |

kubectl 1.36 ↔ cluster 1.37 is within the supported ±1 minor skew.

## Images (Phase 1, pinned by digest)

| Image | Tag | Actual version | Used for |
|---|---|---|---|
| `python` | `3.14-slim@sha256:f184ac05…` | Python 3.14.11 | base of frontend / api / worker |
| `postgres` | `18-alpine@sha256:8b91ad9f…` | PostgreSQL 18.7 | demo DB |
| `valkey/valkey` | `9-alpine@sha256:ae04a502…` | Valkey 9.2.2 | job queue |

Full digests live in `app/Dockerfile` and `charts/demo-app/values.yaml`.

## Python packages (`app/requirements.txt`)

fastapi 0.168.4, uvicorn 0.58.0, prometheus-client 0.27.0, psycopg[binary] 3.3.10, redis 8.2.1 (works with Valkey), httpx 0.29.0; dev: pytest 9.2.0, ruff 0.17.8 (rules in `app/ruff.toml`).

## GitHub Actions (Phase 2, pinned by commit SHA)

| Action | Version | SHA |
|---|---|---|
| actions/checkout | v7.0.1 | `3d3c42e5…` |
| actions/setup-python | v7.1.0 | `6d4fd22b…` |
| docker/setup-buildx-action | v4.4.1 | `f87e5991…` |
| docker/build-push-action | v7.4.0 | `c3c9e263…` |
| aquasecurity/trivy-action | v0.36.0 | `ed142fd0…` |

Full SHAs are in `.github/workflows/ci.yml`. SHA pinning matters: in 2026 attackers re-pointed trivy-action's tags at malicious code; a SHA can't be moved.

## Platform charts (Phase 3)

| Chart | Chart version | App version | Repo |
|---|---|---|---|
| argo-cd | 10.20.12 | Argo CD v3.6.6 | https://argoproj.github.io/argo-helm |
| sealed-secrets | 2.22.0 | v0.41.2 (image from `ghcr.io/bitnami/sealed-secrets-controller`) | https://bitnami.github.io/sealed-secrets (the project's own chart, not the cut-back Bitnami catalog; the old `bitnami-labs.github.io` URL now 404s) |

Argo CD's version appears twice (Makefile `ARGOCD_CHART` for bootstrap, `platform/argocd/apps/argocd.yaml` for self-management); bump both together.

## Observability (Phase 4)

| Chart | Chart version | App version | Repo |
|---|---|---|---|
| kube-prometheus-stack | 96.9.1 | Prometheus Operator v0.96.0 | https://prometheus-community.github.io/helm-charts |
| loki | 7.7.0 | Loki 3.6.20 (single binary, filesystem) | https://grafana.github.io/helm-charts |
| alloy | 1.17.0 | Alloy v1.23.0 | https://grafana.github.io/helm-charts |
| sloth | 0.16.0 | Sloth v0.16.0 (`ghcr.io/slok/sloth`) | https://slok.github.io/sloth |

| Image | Tag | Used for |
|---|---|---|
| `quay.io/prometheuscommunity/postgres-exporter` | `v0.21.1@sha256:a8879475…` | Postgres metrics sidecar (full digest in `charts/demo-app/values.yaml`) |

Chart versions live in `platform/argocd/apps/{monitoring,loki,alloy,sloth}.yaml`. The Loki chart's default is the multi-pod scalable mode with memcached; `platform/logging/loki-values.yaml` switches it to one pod.

## Canary deploys (Phase 5)

| Chart | Chart version | App version | Repo |
|---|---|---|---|
| argo-rollouts | 2.44.2 | Argo Rollouts v1.11.0 (controller only, dashboard off) | https://argoproj.github.io/argo-helm |

Chart version lives in `platform/argocd/apps/argo-rollouts.yaml`.

## Runbook engine (Phase 6)

| Package | Version | Used for |
|---|---|---|
| `kubernetes` (Python client) | 37.0.3 | patch Rollouts (restart, scale, abort) |
| `pyyaml` | 6.0.5 | read runbooks |
| fastapi / uvicorn / httpx / redis | same as the demo app | webhook + approval page, Prometheus/Slack, Valkey requeue |

Pinned in `remediation/engine/requirements.txt`. The image uses the same `python:3.14-slim` digest as the demo app (`remediation/Dockerfile`). CI: `.github/workflows/engine.yml`, image `ghcr.io/siddanthosalli99/runbook-engine:<sha>`.

## AI triage agent (Phase 7)

| Item | Version | Used for |
|---|---|---|
| `ollama/ollama` image | `0.40.25@sha256:d7716607…` (full digest in `Makefile`) | local model server, Docker, 127.0.0.1 only, 4 GB cap (`make ollama-up`) |
| `qwen2.5:3b` (Ollama) | tag as pulled 2026-12-22 | local fallback model (~2 GB) |
| Groq model | `openai/gpt-oss-120b` (config: `groqModel`) | primary free cloud model. Free tier seen 2026-12-22: 100 requests/day, 8,000 tokens/min |
| fastapi / uvicorn / httpx / kubernetes | same as the runbook engine | agent API, model calls, read-only cluster access |

## Chaos testing (Phase 8, installed only for game days)

| Item | Version | Repo / used for |
|---|---|---|
| chaos-mesh chart | 2.8.10 (app v2.8.10, images from `ghcr.io/chaos-mesh`) | https://charts.chaos-mesh.org, Apache-2.0 |
| `registry.k8s.io/pause` | 3.10 | stand-in image for the "database down" pod-failure (chart default is an unpinned `:latest`) |

Chart version lives in the `chaos-mesh.yaml` Argo CD app (`platform/chaos/README.md` says how to install and remove it).

## AWS (Phase 9)

| Item | Version | Used for |
|---|---|---|
| Terraform AWS provider | 6.75.0 (checksums in each `.terraform.lock.hcl`) | all AWS resources |
| k3s | v1.37.4+k3s1 (installer pinned by sha256 in `infra/terraform/cluster/user-data.sh`) | Kubernetes on EC2, same minor version as kind |
| Ubuntu AMI | newest 24.04 LTS when the node is created (not pinned, so it has current security fixes) | EC2 operating system |
