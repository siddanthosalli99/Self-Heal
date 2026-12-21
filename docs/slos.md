# SLOs (draft — Phase 0)

Targets for the demo app. Sloth turns these into Prometheus recording rules and multi-window burn-rate alerts in Phase 4. Numbers get tuned once we see real traffic.

**SLI** = what we measure. **SLO** = the target. **Error budget** = 100% − SLO, the failure we're allowed before we stop shipping and fix reliability.

## Service SLOs

| Service | SLI (good events / all events) | SLO | Window | Error budget |
|---|---|---|---|---|
| API | requests not returning 5xx | 99.5% | 7 days | 0.5% ≈ 50 min of total outage per week |
| API | requests faster than 300 ms | 95% | 7 days | 5% of requests may be slower |
| Frontend | requests not returning 5xx | 99.5% | 7 days | 0.5% |
| Worker | jobs finished within 60 s of being queued | 99% | 7 days | 1% |

**Why 7 days, not the usual 28–30:** the local kind cluster gets recreated often, so a month of history never exists. A 7-day window still makes the burn-rate maths meaningful.

**Why 99.5%, not 99.9%:** a single-node laptop cluster can't honestly promise three nines. Picking an SLO you can actually meet is part of the point.

## Burn-rate alerts (Sloth defaults)

Burn rate = how fast the budget is being spent. A rate of 1 uses exactly the whole budget over the window.

| Severity | Burn rate | Meaning | Action |
|---|---|---|---|
| page (critical) | 14.4× over 1 h (and 5 min) | budget gone in ~12 h | runbook engine + agent triggered |
| ticket (warning) | 6× over 6 h (and 30 min) | slower steady leak | Slack message only |

The short second window stops an alert firing for a spike that's already over.

## Platform goals (measured in Phase 8, not SLOs)

| Metric | Goal |
|---|---|
| MTTD (fault → alert firing) | < 2 min |
| MTTR with automation (alert → metric recovered) | < 5 min for low-risk runbooks |
| Bad canary → rolled back | < 3 min, no human |
| Auto-resolved incidents | ≥ 3 of the fault types with no human |
