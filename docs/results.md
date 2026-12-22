# Results

Measured numbers. Each row says how it was measured.

## Canary auto-rollback (Phase 5, 2026-12-21)

Bad release: one Git commit set `services.frontend.faultsOnStart: "errors"` (~50% of requests return 500).
Canary: 50% of frontend pods for 120 s; analysis every 30 s on the canary's own pods; abort after 2 failed checks.

| Time (UTC) | Event |
|---|---|
| 16:35:28 | bad commit pushed |
| 16:35:42 | canary pod up, analysis starts |
| 16:36:42 | 1st failed check (canary error rate 62%) |
| 16:37:12 | 2nd failed check → rollout aborted |
| 16:37:23 | canary pod gone, 100% on the stable version |

- **Canary start → rollback: ~90 s**, no human involved. Push → rollback: ~2 min.
- Exposure: ~50% of frontend traffic for ~90 s (instead of 100% until someone notices).
- A good release takes ~2 min 10 s to go from canary to 100%.

## Runbook engine (Phase 6, 2026-12-21)

Each fault switched on by hand, everything after it is from the engine's audit log (`make audit`), times UTC.
"Resolved" = Alertmanager reports the alert resolved; "verified" = the engine saw it stay clear for 60 s.

| Scenario | Fault on | Alert → engine | Action | Resolved | Verified | Human |
|---|---|---|---|---|---|---|
| api `errors` | 16:53:45 | 16:55:28 | restart api (+ frontend, see below) same second | 16:56:28 | 16:57:28 | none |
| worker `stall` | 16:57:35 | 16:59:13 | requeue 1 stuck job + restart worker, same second | 17:00:13 | 17:00:58 | none |
| frontend `latency` | 17:24:02 | 17:25:43 | restart frontend, same second | 17:26:43 | 17:27:43 | none |
| api `db_exhaustion` (2026-12-22, after 3 fixes) | 01:00:34 | 01:02:13 | delete api pod (0 available, so no rolling restart) + frontend restart, same second | 01:03:13 | 01:03:43 | none |
| frontend crash loop (bad Git commit) | 17:00:41 (push) | 17:02:28 | approval requested (high risk) → approved 17:19:24 → abort same second | 17:22:28 | 17:22:40 | 1 click |

- **Fault → fixed, no human: ~2 min 40 s.** ~100 s is detection (1-min rate windows + `for: 1m`), the action takes under 1 s, and the alert resolves ~60 s later.
- The crash loop waited 17 min for a human: the first link expired unused (15 min) and Alertmanager's 15-min re-send made a new one. After the click: abort in 0.1 s, alert resolved in 3 min (the alert looks back 2 min).
- Rule-based limit: the api `errors` fault also pushed the frontend's error rate over 5%, so the frontend was restarted too, for nothing. Finding the real cause is the Phase 7 agent's job.
- The stable frontend kept serving the whole time during the crash loop (canary), so users only lost the canary's share.
- The first db_exhaustion run (2026-12-21) failed and escalated after 5 min: it found 3 engine bugs (see PROGRESS.md, session 7). The row above is the rerun.
- Slack: every engine message from the rerun went to `#incidents` through the sealed webhook.
- Not yet measured: the same faults with no automation (Phase 8 before/after).

### Restart downtime (1 replica)

Probe: `GET /healthz` on the frontend Service 10×/s from inside the cluster (new connection each time, 2 s timeout), while the frontend was restarted exactly as the engine does it (`spec.restartAt`).

- **12 of 271 probes failed, 17:31:51–17:31:58: ~7 s of downtime per restart.** With one replica, Argo Rollouts stops the old pod before the new one is Ready.
- So every auto-restart costs ~7 s of full outage for that service. Fix if needed: 2 replicas (+~64 MiB RAM each). Not done yet, to keep the laptop lean.
