# Postmortem: the "database down" alert stayed silent while the database was down

**Date:** 2026-12-22 · **Type:** planned game day (`db-down`) · **Times:** UTC

## Summary

We took Postgres down for 4 minutes. Orders and pages failed the whole time. `DemoPostgresDown`, the alert written for exactly this, never fired. Two frontend alerts did fire, but they pointed at the wrong place, and the AI agent blamed the API.

## Impact

- Users got errors or timeouts for 243 s: the 240 s outage we chose, plus about 3 s to reconnect.
- Anyone on call would have started with the frontend or the API instead of the database.

## Timeline

| Time | Event |
|---|---|
| 04:19:10 | Postgres pod is taken down. Users are affected within 1 s |
| 04:20:28 | `DemoHighErrorRate` for the frontend reaches the engine |
| 04:20:31 | AI: "API service is not ready", suggests restarting the API. The engine asks for approval |
| 04:20:43 | `DemoHighLatency` for the frontend arrives. Same AI answer, second approval link |
| 04:23:10 | Experiment ends and Postgres comes back |
| 04:23:13 | App works again without help |
| – | `DemoPostgresDown` never fired |

## Root cause

The alert rule was `pg_up == 0`. The exporter that reports `pg_up` runs **in the same pod as Postgres**. When the whole pod went down, the metric did not become 0, it disappeared. A comparison against a missing metric returns nothing, so the alert had nothing to fire on.

**Contributing factor:** we had already noticed while building the alerts that `pg_up` behaved oddly, wrote it down as something to check, and had never tested this alert against a real outage.

## What went well

- The symptom alerts fired after 80 s, so the outage itself was not missed.
- The app reconnected by itself in about 3 s, with no restart.
- Neither suggested API restart ran. They would not have helped.

## What went badly

- The one alert that names the cause was the one that failed.
- Without it, the AI had weaker evidence and named the wrong service.

## Where we got lucky

The first symptom alerts had been tested. If they had the same flaw, nothing would have fired.

## Actions

| Action | Status |
|---|---|
| Alert on `pg_up == 0 or absent(pg_up)` | Done (`6b169f3`). Fired after 75 s and 85 s in two repeat runs |
| Keep "no runbook" for a database outage: a human decides | Kept on purpose |
| Stop the rules from restarting the frontend when the database is the cause | Open. In the repeat run only a cooldown from an earlier fix blocked a useless restart |

In the repeat run with the fixed alert, the AI named Postgres as the cause on all three alerts and suggested no action.

## Lesson

Missing data is not the same as healthy. Test an alert by causing the failure it is meant to catch.
