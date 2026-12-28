# Demo app (the test patient)

`frontend` (HTML page) → `api` (orders in Postgres, one job per order in Valkey) → `worker` (marks orders done).
All three are FastAPI on port 8000, built from one `Dockerfile` (`--build-arg SERVICE=...`), with:
`/healthz` (liveness), `/readyz` (readiness), `/metrics` (Prometheus), JSON logs on stdout.

```bash
make setup        # cluster + Argo CD; Argo CD deploys this chart from Git (namespace demo)
make test         # unit tests
kubectl -n demo port-forward svc/frontend 8080:8000   # then open http://localhost:8080
```

`public/` is a fourth image: the page where strangers may break the shop on AWS ([infra/terraform/README.md](../infra/terraform/README.md)).
See it locally with `kubectl -n demo port-forward svc/public 8082:8000`. It has no fault switches and no `/metrics`.
Outside my own clusters it only refuses to break anything: its token for the engine is sealed for them. Use `make demo` there.

## Fault switches

Runtime faults are per pod, in memory: `POST /faults/<name>?on=true|false`, `GET /faults` to see them.
A pod restart clears them, the same way restarting a leaky process "fixes" it.

| Fault | Service | How to switch | What happens | What fixes it |
|---|---|---|---|---|
| `latency` | all | `/faults/latency` | +2 s on every request | switch off / restart |
| `errors` | all | `/faults/errors` | ~50% of requests return 500 | switch off / restart |
| `memory_leak` | all | `/faults/memory_leak` | +5 MiB/s until OOMKilled at 256 Mi (~45 s) | restart (happens on its own) |
| `db_exhaustion` | api | `/faults/db_exhaustion` | holds every Postgres connection (max 30); orders fail, readiness fails | switch off / restart api |
| `stall` | worker | `/faults/stall` | worker hangs on one job; `worker_queue_depth{queue="jobs"}` grows, one job stuck in `processing` | switch off / restart worker + requeue `processing` |
| crash loop | any | Helm value `services.<name>.crashOnStart=true` | container exits at start → CrashLoopBackOff | roll back the config |

Probes (`/healthz`, `/readyz`, `/metrics`) and `/faults*` are never affected by faults.

Example: `kubectl -n demo port-forward svc/api 8081:8000` then `curl -X POST "localhost:8081/faults/errors?on=true"`.
With more than one replica, a Service port-forward reaches one pod only; port-forward to a pod to choose which.
