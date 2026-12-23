# Postmortem: slow pages for 10 minutes while a fix waited for approval

**Date:** 2026-12-22 · **Type:** planned game day (`network-delay`) · **Times:** UTC

## Summary

We added 800 ms of network delay between the frontend and the API. Every page took over 1.6 s. The platform noticed in 90 s and had the right fix (restart the frontend), but the AI agent blamed the API instead. The engine sends disagreements to a human, and nobody clicked. The app was still broken when we ended the experiment after 10 minutes.

## Impact

- All 368 user probes failed or took over 1 s, from the first second until we stopped the experiment.
- No data was lost. Pages loaded, but slowly.

## Timeline

| Time | Event |
|---|---|
| 03:53:38 | Earlier experiment kills the API pod. Kubernetes replaces it in 12 s, leaving probe-failure events behind |
| 03:56:32 | Network delay starts. Users are affected within 1 s |
| 03:57:58 | `DemoHighLatency` for the frontend reaches the engine |
| 03:58:01 | AI: "API service is unhealthy (readiness probe failures…)", confidence 78%, suggests restarting the **API** |
| 03:58:02 | That differs from `rules.yaml` (restart the frontend), so the engine posts an approval link, valid for 15 min |
| 04:06:32 | Nobody has clicked. We end the experiment at its 10-minute limit |
| 04:07:58 | Alert resolves |

## Root cause

The outage was caused by the injected delay. It lasted this long because **a disagreement between the AI and the rules had no safe default**: the engine held back the rules fix while it waited, and would have run nothing when the link expired.

**Contributing factors**

- The AI reads 15 minutes of Kubernetes events. The probe failures from the pod kill 3 minutes earlier looked like a current API problem.
- Every health probe stayed green, so Kubernetes had no reason to act.

## What went well

- The alert fired inside the 2-minute goal.
- The approval gate worked as designed: the wrong fix did not run on its own.

## What went badly

- Adding the AI made this incident worse. With rules only, the same fault was fixed in 85 s.
- 78% confidence told us nothing useful about whether the answer was right.

## Where we got lucky

It was an experiment with an end time. A real slow path would have stayed slow until someone looked at Slack.

## Actions

| Action | Status |
|---|---|
| When an AI suggestion expires and the alert is still firing, run the `rules.yaml` fix | Done (`f780d2c`), covered by unit tests. In a live test it started 3 s after Alertmanager's re-send had already triggered the fix, so approvals now expire after 12 min instead of 15. Seen making the repair itself on 2026-12-22, 828 s after the fault (`docs/live-test-report.md`) |
| Leave 15 minutes between experiments so old events age out | Done. In the repeat run the AI chose the frontend and it healed in 110 s |
| Give the AI only recent or unresolved events | Done (`b486d6d`). It stopped one kind of wrong answer, but no overall improvement was measured (`docs/results.md`) |

The first action should cap the delay at about 14 minutes. It does not remove it: a wrong disagreement still costs 12 minutes if nobody answers.

## Lesson

A safety gate needs a timeout and a default. "Wait for a human" is only safe if someone is there.
