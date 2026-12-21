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
