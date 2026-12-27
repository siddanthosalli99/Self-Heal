"""Public page: a visitor breaks the demo shop with a button and watches the platform repair it.

The only part of the platform that strangers can reach. It doesn't use create_app: that would publish /faults and
/metrics. Visitors choose a fault from a fixed list and send nothing else; what they see is picked field by field.
"""
import logging
import os
import re
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from app_common import log_event

ENGINE_URL = os.getenv("ENGINE_URL", "http://localhost:8090")
PAGE = (Path(__file__).parent / "index.html").read_text()
# Same hosts as in the cluster: http://<service>:8000. Connection: close, like the frontend's own client.
web = httpx.Client(timeout=6, headers={"Connection": "close"})
logging.getLogger("httpx").setLevel(logging.WARNING)   # one line per request would be 90,000 a day

FAULTS = {   # id: (service, fault switch, what the visitor reads)
    "api-errors": ("api", "errors", "Make the API fail", "Half of its answers become errors."),
    "api-slow": ("api", "latency", "Slow the API down", "Every request takes 2 seconds longer."),
    "db-full": ("api", "db_exhaustion", "Use up the database", "The API grabs every free connection and keeps it."),
    "worker-stuck": ("worker", "stall", "Freeze the worker", "It hangs on one job, and orders pile up behind it."),
    "frontend-errors": ("frontend", "errors", "Make the website fail", "Half of the page loads become errors."),
}
SERVICES = ("frontend", "api", "worker")
OPEN = {"looking", "waiting", "repairing", "asking"}   # the engine is still busy with it
POLL = 5                  # seconds
STALE = 60                # older news than this is no basis for breaking something
COOLDOWN = 10 * 60 + 30   # the engine won't restart a service twice in 10 min: a second fault would stay unrepaired
MAX_ACTIONS = 5           # an hour. The engine stops at 6; one is left for a second repair of the same fault
GIVE_UP = 20 * 60         # a fault that nothing repaired is switched off, so the next visitor finds a working shop

lock = threading.Lock()
probes = deque(maxlen=60)   # (ok, ms) of the shop's page
on_since = {}               # (service, switch) -> when we first saw it on
last_break = {}             # what the last visitor broke: id, at
news = {"at": 0, "faults": [], "queue": None, "incidents": []}


def story(event, incident):
    """One audit event in plain words, or None. Only named fields: raw errors and approval ids stay inside."""
    e, kind = event, event["event"]
    fix, service = e.get("runbook"), incident["service"]
    if kind == "triage":
        cause = re.sub(r"https?://\S+|www\.\S+", "[link removed]", str(e.get("root_cause") or ""))[:300]
        return f"The AI's diagnosis: {cause}" if e.get("provider") != "rules" and cause else \
            "No AI answer this time, so fixed rules decide"
    return {
        "alert_received": f"Prometheus noticed: {incident['alert']} on {service}",
        "triage_failed": "No AI answer this time, so fixed rules decide",
        "waiting_for": "Waiting: the cause is in a service this one depends on",
        "waiting_out": "Waiting: the cause is in a service this one depends on",
        "approval_requested": f"The AI suggests {fix}, which differs from the rules. A human has 12 minutes to answer, "
                              "then the rules decide",
        "approval_expired": "Nobody answered, so the AI's suggestion is dropped",
        "approved": "A human approved it",
        "rejected": "A human rejected it",
        "blocked": f"The safety checks refused {fix or 'to act'}",
        "no_runbook": "No approved fix exists for this alert, so a human has to look",
        "action_started": f"Running the approved fix: {fix}",
        "action_done": "Fix applied. Checking that the alert really clears",
        "verified": "Repaired: the alert stayed clear for a minute",
        "verify_failed": "The fix didn't help, so a human has to look",
        "action_failed": "The fix failed, so a human has to look",
        "resolved": "The cause was repaired, and this went away with it",
        "alert_ended": "The alert ended by itself",
    }.get(kind)


def refusal(fault, now):
    """Why this can't be broken right now, and for how many seconds. None = go ahead."""
    if now - news["at"] > STALE:
        return "The healer isn't answering, so nothing may be broken right now.", None
    if news["faults"]:
        return "Something is broken already. Watch it being repaired first.", None
    if any(i["state"] in OPEN and now - i["started"] < GIVE_UP for i in news["incidents"]):
        return "The healer is still working on the last problem.", None
    actions = [(e["ts"], i["service"]) for i in news["incidents"] for e in i["events"] if e["event"] == "action_started"]
    recent = sorted(ts for ts, _ in actions if now - ts < 3600)
    if len(recent) >= MAX_ACTIONS:
        return "The healer may only act a few times an hour, and that is used up.", recent[-MAX_ACTIONS] + 3600 - now
    # Alerts about postgres are repaired by restarting the api
    last = max((ts for ts, on in actions if {"postgres": "api"}.get(on, on) == FAULTS[fault][0]), default=0)
    if now - last < COOLDOWN:
        return "This service was repaired a moment ago and has to rest first.", last + COOLDOWN - now
    return None


def switch(service, name, on):
    web.post(f"http://{service}:8000/faults/{name}", params={"on": on}, timeout=20).raise_for_status()


def look():
    """Ask everything once, for all visitors together: more visitors don't mean more load."""
    start = time.time()
    try:
        ok = web.get("http://frontend:8000/").status_code == 200
    except httpx.HTTPError:
        ok = False
    probes.append((ok, round((time.time() - start) * 1000)))
    try:
        r = web.get("http://api:8000/orders/stats")
        queue = r.json()["queue_depth"] if r.status_code == 200 else None
    except httpx.HTTPError:
        queue = None
    with lock:   # nobody may break something between this answer and writing it down
        faults = []
        for service in SERVICES:
            try:
                faults += [(service, name) for name, on in web.get(f"http://{service}:8000/faults").json().items() if on]
            except httpx.HTTPError:   # restarting: its fault is gone, or shows up again in the next round
                continue
        r = web.get(f"{ENGINE_URL}/api/incidents", headers={"Authorization": f"Bearer {os.getenv('READ_TOKEN', '')}"})
        r.raise_for_status()
        # "/" = a service outside the demo: none of a visitor's business
        incidents = [i for i in r.json() if i["service"] and "/" not in i["service"]]
        news.update(at=time.time(), faults=faults, queue=queue, incidents=incidents)
        for gone in set(on_since) - set(faults):
            del on_since[gone]
        for f in faults:
            if time.time() - on_since.setdefault(f, time.time()) > GIVE_UP:
                log_event("fault switched off, nothing repaired it", service=f[0], fault=f[1])
                switch(*f, False)


def keep_looking():
    while True:
        try:
            look()
        except Exception as exc:   # `news` gets old, and refusal() then says no
            log_event("could not look", error=str(exc)[:200])
        time.sleep(POLL)


@asynccontextmanager
async def lifespan(app):
    threading.Thread(target=keep_looking, daemon=True).start()
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    response.headers.update({
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                   "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return response


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def home():
    return PAGE


@app.get("/api/state")
def state():
    now = time.time()
    buttons = []
    for id_, (_, _, title, what) in FAULTS.items():
        no = refusal(id_, now)
        buttons.append({"id": id_, "title": title, "what": what, "why_not": no and no[0], "wait": no and no[1]})
    return {
        "now": now,
        "fresh": now - news["at"] <= STALE,
        "broken": [f"{service}: {name}" for service, name in news["faults"]],
        "queue": news["queue"],
        "probes": list(probes),
        "last_break": {"title": FAULTS[last_break["id"]][2], "at": last_break["at"]} if last_break else None,
        "buttons": buttons,
        "incidents": [{
            "started": i["started"], "alert": i["alert"], "service": i["service"], "state": i["state"],
            "events": [{"ts": e["ts"], "text": text} for e in i["events"] if (text := story(e, i))],
        } for i in news["incidents"][:8]],
    }


@app.post("/api/break/{fault}")
def break_it(fault: str):
    if fault not in FAULTS:
        raise HTTPException(404)
    with lock:   # two visitors at once: the second one sees the first one's fault
        now = time.time()
        if no := refusal(fault, now):
            raise HTTPException(409, no[0])
        service, name = FAULTS[fault][:2]
        try:
            switch(service, name, True)
        except httpx.HTTPError as exc:
            log_event("could not break it", error=str(exc)[:200])
            raise HTTPException(503, "That service isn't answering. Try again in a minute.") from exc
        news["faults"] = [(service, name)]
        last_break.update(id=fault, at=now)
    log_event("a visitor broke something", service=service, fault=name)
    return {"broken": fault}
