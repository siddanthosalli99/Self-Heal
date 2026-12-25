# SLOs

Targets for the demo app, defined in `platform/slos/demo-app.yaml`. The Sloth controller turns them into Prometheus recording rules and multi-window burn-rate alerts (`ApiAvailabilityBudgetBurn`, `ApiLatencyBudgetBurn`, `FrontendAvailabilityBudgetBurn`, `WorkerJobSuccessBudgetBurn`). Probe, `/metrics` and `/faults` requests are excluded.

**SLI** = what we measure. **SLO** = the target. **Error budget** = 100% − SLO, the failure we're allowed before we stop shipping and fix reliability.

## Service SLOs

| Service | SLI (good events / all events) | SLO | Window | Error budget |
|---|---|---|---|---|
| API | requests not returning 5xx | 99.5% | 7 days | 0.5% ≈ 50 min of total outage per week |
| API | requests faster than 250 ms | 95% | 7 days | 5% of requests may be slower |
| Frontend | requests not returning 5xx | 99.5% | 7 days | 0.5% |
| Worker | jobs processed without an error | 99% | 7 days | 1% |

Changed from the first draft: latency is 250 ms because that is a histogram bucket boundary (300 ms isn't, so it can't be measured exactly). The worker SLI is job success because the app has no metric for job age; queue backlog is covered by the `DemoWorkerQueueBacklog` alert instead.

**Why 7 days, not the usual 28–30:** the local kind cluster gets recreated often, so a month of history never exists. A 7-day window still makes the burn-rate maths meaningful.

**Why 99.5%, not 99.9%:** a single-node laptop cluster can't honestly promise three nines. Picking an SLO you can actually meet is part of the point.

## Burn-rate alerts

Burn rate = how fast the budget is being spent. A rate of 1 uses exactly the whole budget over the window.

Sloth only ships windows for 28/30-day SLOs, so `platform/argocd/apps/sloth.yaml` defines 7-day windows with the standard burn rates (budget % = burn rate × long window ÷ 7 days):

| Severity | Burn rate | Windows (long / short) | Budget used | Meaning |
|---|---|---|---|---|
| page (critical) | 14.4× | 1 h / 5 min | 8.57% | budget gone in ~12 h |
| page (critical) | 6× | 6 h / 30 min | 21.43% | budget gone in ~28 h |
| ticket (warning) | 3× | 1 d / 2 h | 42.86% | slow steady leak |
| ticket (warning) | 1× | 3 d / 6 h | 42.86% | on track to miss the SLO |

The short window stops an alert firing for a spike that's already over. Verified: the `errors` fault fired `ApiAvailabilityBudgetBurn` and `FrontendAvailabilityBudgetBurn`.

## Platform goals (measured in the chaos tests, not SLOs)

| Metric | Goal |
|---|---|
| MTTD (fault → alert firing) | < 2 min |
| MTTR with automation (alert → metric recovered) | < 5 min for low-risk runbooks |
| Bad canary → rolled back | < 3 min, no human |
| Auto-resolved incidents | ≥ 3 of the fault types with no human |
