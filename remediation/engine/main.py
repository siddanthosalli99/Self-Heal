"""HTTP side of the runbook engine: Alertmanager webhook in, approval page for humans."""
import os
import threading
from html import escape

import api
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

import ops
from engine import Engine, load_runbooks

runbooks, rules = load_runbooks(os.getenv("RUNBOOKS_DIR", "/srv/runbooks"))
engine = Engine(runbooks, rules, ops, os.getenv("AUDIT_PATH", "/data/audit.jsonl"),
                dry_run=os.getenv("DRY_RUN", "false").lower() == "true",
                max_actions_per_hour=int(os.getenv("MAX_ACTIONS_PER_HOUR", "6")),
                public_url=os.getenv("PUBLIC_URL", "http://localhost:8090"),
                demo=os.getenv("DEMO", "true").lower() == "true")
app = FastAPI(title="runbook-engine")
app.include_router(api.router(engine))


@app.get("/healthz")
def healthz():
    return {"status": "ok", "dry_run": engine.dry_run}


@app.post("/alerts")
def alerts(payload: dict):
    # Answer Alertmanager at once; fixing and verifying takes minutes.
    for alert in payload.get("alerts", []):
        threading.Thread(target=engine.handle_alert, args=(alert,), daemon=True).start()
    return {"accepted": len(payload.get("alerts", []))}


def page(body):
    return HTMLResponse(f"<!doctype html><title>Runbook approval</title>"
                        f"<body style='font-family:sans-serif;max-width:40em;margin:2em auto'>{body}</body>")


@app.get("/approvals/{aid}")
def approval_page(aid: str, token: str = ""):
    # GET only shows the request; acting needs the POST below (so a link preview can't approve).
    a = engine.get_approval(aid, token)
    if not a:
        return page("<h2>Link invalid, already used or expired.</h2>")
    rows = "".join(f"<tr><th align=left>{k}</th><td>{escape(str(a[k]))}</td></tr>"
                   for k in ("alert", "service", "runbook", "description", "risk", "if_rejected_or_expired", "incident"))
    act = f"/approvals/{escape(aid)}?token={escape(token)}"
    buttons = "".join(f"<form method=post action='{act}&decision={d}' style='display:inline'>"
                      f"<button style='font-size:1.2em;margin:.5em'>{d.title()}</button></form>"
                      for d in ("approve", "reject"))
    return page(f"<h2>Approve this fix?</h2><table>{rows}</table>{buttons}")


@app.post("/approvals/{aid}")
def approval_decide(aid: str, token: str = "", decision: str = ""):
    if decision not in ("approve", "reject"):
        return page("<h2>Unknown decision.</h2>")
    return page(f"<h2>Result: {escape(engine.decide(aid, token, decision == 'approve'))}</h2>")
