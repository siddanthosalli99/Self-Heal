"""Worker: takes jobs from Valkey and marks orders done in Postgres.

Reliable-queue pattern: a job is moved from `jobs` to `processing` while it runs and
removed only when finished. If the worker hangs or dies, the job stays in `processing`
("stuck"), which is what the "restart worker and requeue stuck jobs" runbook fixes.
"""
import logging
import os
import threading
import time

import psycopg
import redis
from fastapi import Response
from prometheus_client import Counter, Gauge

from app_common import create_app, log_event

DB_DSN = (f"host={os.getenv('DB_HOST', 'localhost')} dbname={os.getenv('DB_NAME', 'demo')} "
          f"user={os.getenv('DB_USER', 'demo')} password={os.getenv('DB_PASSWORD', '')} connect_timeout=3")
# No client retries: work_loop retries itself, and /metrics must answer within the 10 s scrape when Valkey is down.
queue = redis.Redis(host=os.getenv("VALKEY_HOST", "localhost"), socket_connect_timeout=2, socket_timeout=5, retry=None)

JOBS_DONE = Counter("worker_jobs_processed_total", "Jobs processed", ["result"])
QUEUE_DEPTH = Gauge("worker_queue_depth", "Jobs waiting", ["queue"])
LAST_JOB = Gauge("worker_last_job_timestamp_seconds", "Unix time the last job finished")


def _depth(name):
    try:
        return queue.llen(name)
    except redis.RedisError:
        return -1  # -1 = can't reach Valkey


QUEUE_DEPTH.labels("jobs").set_function(lambda: _depth("jobs"))
QUEUE_DEPTH.labels("processing").set_function(lambda: _depth("processing"))

# "stall" = the worker takes a job and hangs on it, so the queue backs up behind it
app = create_app(extra_faults=["stall"])


def work_loop():
    while True:
        try:
            job = queue.blmove("jobs", "processing", timeout=1, src="RIGHT", dest="LEFT")
            if job is None:
                continue
            while app.state.faults["stall"]:
                time.sleep(1)
            try:
                order_id = int(job)
            except ValueError:   # trying it again can't help, and the exception would end this thread for good
                queue.lrem("processing", 1, job)
                JOBS_DONE.labels("error").inc()
                log_event("job dropped: not an order id", logging.ERROR, job=repr(job)[:80])
                continue
            with psycopg.connect(DB_DSN) as conn:
                conn.execute("UPDATE orders SET status = 'done' WHERE id = %s", (order_id,))
            queue.lrem("processing", 1, job)
            JOBS_DONE.labels("ok").inc()
            LAST_JOB.set_to_current_time()
            log_event("job done", order_id=order_id)
        except (redis.RedisError, psycopg.Error) as exc:
            # job (if any) stays in `processing`; the requeue runbook recovers it
            JOBS_DONE.labels("error").inc()
            log_event("job failed", logging.ERROR, error=str(exc))
            time.sleep(2)


threading.Thread(target=work_loop, daemon=True).start()


@app.get("/readyz")
def readyz(response: Response):
    try:
        queue.ping()
        return {"status": "ready"}
    except redis.RedisError as exc:
        response.status_code = 503
        return {"status": "not ready", "error": str(exc)}
