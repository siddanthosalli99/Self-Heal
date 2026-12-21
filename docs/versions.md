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

fastapi 0.168.4, uvicorn 0.58.0, prometheus-client 0.27.0, psycopg[binary] 3.3.10, redis 8.2.1 (works with Valkey), httpx 0.29.0; dev: pytest 9.2.0.
