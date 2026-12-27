"""API: stores orders in Postgres and queues a job per order in Valkey."""
import logging
import os
from typing import Annotated

import psycopg
import redis
from fastapi import HTTPException, Query, Response

from app_common import create_app, log_event

DB_DSN = (f"host={os.getenv('DB_HOST', 'localhost')} dbname={os.getenv('DB_NAME', 'demo')} "
          f"user={os.getenv('DB_USER', 'demo')} password={os.getenv('DB_PASSWORD', '')} connect_timeout=3")
# Fail before the frontend gives up (5 s). The client's own defaults (10 retries, 5 s to connect) hung for a minute.
queue = redis.Redis(host=os.getenv("VALKEY_HOST", "localhost"), socket_connect_timeout=2, socket_timeout=3, retry=None)

SCHEMA = ("CREATE TABLE IF NOT EXISTS orders (id serial PRIMARY KEY, item text NOT NULL,"
          " status text NOT NULL DEFAULT 'queued', created_at timestamptz DEFAULT now())")

held_connections = []  # filled by the db_exhaustion fault


def on_fault_change(name, on):
    if name != "db_exhaustion":
        return
    if on:
        # grab connections until Postgres says "too many clients"
        try:
            while len(held_connections) < 200:
                held_connections.append(psycopg.connect(DB_DSN))
        except psycopg.OperationalError:
            pass
        log_event("holding db connections", count=len(held_connections))
    else:
        while held_connections:
            held_connections.pop().close()


app = create_app(extra_faults=["db_exhaustion"], on_fault_change=on_fault_change)


def db():
    # shortcut: new connection per request, no pool; fine at demo traffic, use psycopg_pool if load grows
    return psycopg.connect(DB_DSN)


@app.get("/readyz")
def readyz(response: Response):
    try:
        with db() as conn:
            conn.execute(SCHEMA)  # doubles as the DB check; table exists before we take traffic
        queue.ping()
        return {"status": "ready"}
    except Exception as exc:
        response.status_code = 503
        return {"status": "not ready", "error": str(exc)}


@app.post("/orders")
def create_order(item: Annotated[str, Query(pattern=r"^[^\x00]*$")] = "widget"):   # Postgres stores no null byte
    try:
        with db() as conn:
            order_id = conn.execute("INSERT INTO orders (item) VALUES (%s) RETURNING id", (item,)).fetchone()[0]
        queue.lpush("jobs", order_id)
    except (psycopg.OperationalError, redis.RedisError) as exc:
        log_event("order failed", logging.ERROR, error=str(exc))
        raise HTTPException(503, "dependency unavailable") from exc
    log_event("order created", order_id=order_id, item=item)
    return {"id": order_id, "status": "queued"}


@app.get("/orders/stats")
def order_stats():
    try:
        with db() as conn:
            rows = conn.execute("SELECT status, count(*) FROM orders GROUP BY status").fetchall()
        depth = queue.llen("jobs")
    except (psycopg.OperationalError, redis.RedisError) as exc:
        log_event("stats failed", logging.ERROR, error=str(exc))
        raise HTTPException(503, "dependency unavailable") from exc
    return {"by_status": dict(rows), "queue_depth": depth}
