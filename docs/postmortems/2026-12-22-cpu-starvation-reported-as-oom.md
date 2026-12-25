# Postmortem: CPU starvation was reported as an out-of-memory kill

**Date:** 2026-12-22 · **Type:** planned game day (`cpu-stress`) · **Times:** UTC

## Summary

We starved the API container of CPU. Kubernetes restarted it and users were fine again after 64 s, before any alert fired. The alert that arrived afterwards said the container had run out of memory. It had not. The AI agent believed the alert and suggested adding a replica.

## Impact

- 52 of 139 user probes failed or took over 1 s, all in the first 64 s.
- Three approval requests were posted for a problem that was already fixed, one of them based on a wrong cause.

## Timeline

| Time | Event |
|---|---|
| 05:20:23 | 16 CPU stress workers start in the API container. Users are affected within 1 s |
| about 05:21:27 | Kubernetes has restarted the container after failed liveness probes, and pages are fast again |
| 05:21:45 | `DemoContainerOOMKilled` for the API reaches the engine |
| 05:21:48 | AI: "memory limit too low for occasional spikes", confidence 80%, suggests `scale-up`. The engine asks for approval |
| 05:22:00 | Frontend error and latency alerts arrive, though users have already recovered. Two more approval requests |
| 05:23:00 | Frontend alerts resolve |
| 05:26:45 | `DemoContainerOOMKilled` resolves |

## Root cause

The alert treats **exit code 137** as an out-of-memory kill. That code only means the process was killed with SIGKILL. Here the starved process could not react to the kubelet's polite stop signal (SIGTERM) in time, so the kubelet followed with SIGKILL, which gives the same 137.

**Contributing factor:** the exit-code match is there for a reason. On kind, a real out-of-memory kill is sometimes labelled `Error` instead of `OOMKilled` (found while building the alerts), so matching only the label would miss real ones.

## What went well

- The liveness probe fixed the problem faster than any alert could have. Without our automation, recovery took 66 s, practically the same.
- The approval gate stopped a scale-up that would not have helped.

## What went badly

- The alert name states a cause it cannot prove, and the AI repeated it as fact.
- Alerts look back over a time window, so they fired after recovery and asked a human to act on nothing.

## Where we got lucky

`scale-up` always needs approval. Had the wrong diagnosis matched a low-risk rule, it would have run.

## Actions

| Action | Status |
|---|---|
| Alert text now names both causes: memory limit hit, or starved and failed its liveness probe | Done |
| Rename the alert so it does not claim a cause | Open. The name is also used by the engine's tests and the AI eval set |
| Add CPU throttling to the evidence the AI sees | Open |

## Lesson

An alert should say what was observed, not guess why. Everything downstream, human or AI, inherits the guess.
