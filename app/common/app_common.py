"""Shared bits for all three services: JSON logs, /metrics, probes and fault switches.

Faults live in memory, per pod. That is on purpose: restarting a pod clears them,
just like restarting a real leaky process "fixes" it. A crash loop is the exception:
it comes from config (env CRASH_ON_START), so only a rollback/config change fixes it.
"""
import asyncio
import json
import logging
import os
import random
import sys
import threading
import time

from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

SERVICE = os.getenv("SERVICE_NAME", "app")

REQUESTS = Counter("http_requests_total", "HTTP requests", ["service", "method", "path", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["service", "method", "path"])

COMMON_FAULTS = ["latency", "errors", "memory_leak"]
QUIET_PATHS = {"/metrics", "/healthz", "/readyz"}  # probes/scrapes (and /faults*): no fault injection, no access log


class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {"ts": self.formatTime(record), "level": record.levelname, "service": SERVICE, "msg": record.getMessage()}
        entry.update(getattr(record, "extra_fields", {}))
        return json.dumps(entry)


def get_logger():
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    return logging.getLogger(SERVICE)


log = get_logger()


def log_event(msg, level=logging.INFO, **fields):
    log.log(level, msg, extra={"extra_fields": fields})


def _leak_memory(app):
    leaked = []
    while app.state.faults["memory_leak"]:
        leaked.append(b"\x01" * 5 * 1024 * 1024)  # 5 MiB/s, written so it really counts as RSS
        time.sleep(1)
    # switched off: `leaked` goes out of scope and is freed


def create_app(extra_faults=(), on_fault_change=None):
    if os.getenv("CRASH_ON_START", "false").lower() == "true":
        log_event("CRASH_ON_START is set, exiting", logging.ERROR)
        sys.exit(1)

    app = FastAPI(title=SERVICE)
    app.state.faults = {name: False for name in COMMON_FAULTS + list(extra_faults)}
    # A "bad release" baked into config (e.g. FAULTS_ON_START=errors), used to test canary rollback.
    # Flags only: fine for errors/latency; memory_leak needs the /faults toggle to start its thread.
    for name in filter(None, os.getenv("FAULTS_ON_START", "").split(",")):
        app.state.faults[name.strip()] = True

    @app.middleware("http")
    async def observe(request: Request, call_next):
        quiet = request.url.path in QUIET_PATHS or request.url.path.startswith("/faults")
        start = time.perf_counter()
        faults = app.state.faults
        if not quiet and faults["latency"]:
            await asyncio.sleep(2)
        try:
            response = await call_next(request)
        except Exception as exc:
            log_event("unhandled error", logging.ERROR, path=request.url.path, error=str(exc))
            response = Response("internal error", status_code=500)
        # injected after the handler ran, so the route label is set (like a bug failing late)
        if not quiet and faults["errors"] and random.random() < 0.5:
            response = Response("injected error", status_code=500)
        # read route after the call: routing fills it in
        route = request.scope.get("route")
        path = route.path if route else "unmatched"
        duration = time.perf_counter() - start
        REQUESTS.labels(SERVICE, request.method, path, response.status_code).inc()
        LATENCY.labels(SERVICE, request.method, path).observe(duration)
        if not quiet:
            log_event("request", method=request.method, path=request.url.path,
                      status=response.status_code, duration_ms=round(duration * 1000, 1))
        return response

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/faults")
    def list_faults():
        return app.state.faults

    @app.post("/faults/{name}")
    def set_fault(name: str, on: bool = True):
        if name not in app.state.faults:
            raise HTTPException(404, f"unknown fault, choose from {list(app.state.faults)}")
        was_on = app.state.faults[name]
        app.state.faults[name] = on
        # INFO on purpose: the triage agent reads warnings, and this line would hand it the answer.
        log_event("fault switched", fault=name, on=on)
        if name == "memory_leak" and on and not was_on:
            threading.Thread(target=_leak_memory, args=(app,), daemon=True).start()
        if on_fault_change:
            on_fault_change(name, on)
        return app.state.faults

    return app
