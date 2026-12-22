"""HTTP side of the triage agent. The runbook engine POSTs an alert here and gets a diagnosis back."""
import os
import re

from fastapi import FastAPI, HTTPException

from agent.triage import triage
from providers.llm import LLM
from tools import evidence

PROVIDERS = [LLM(n.strip(), max_calls_per_day=int(os.getenv("MAX_CALLS_PER_DAY", "50")))
             for n in os.getenv("PROVIDERS", "groq").split(",") if n.strip()]
app = FastAPI(title="triage-agent")


@app.get("/healthz")
def healthz():
    return {"status": "ok", "providers": [f"{p.name}/{p.model}: {p.available() or 'ready'}" for p in PROVIDERS]}


def _checked(req):
    # These names go into PromQL/LogQL/API paths: allow plain names only.
    alert, service = req.get("alert", ""), req.get("service", "")
    if not re.fullmatch(r"[A-Za-z0-9_]+", alert) or not re.fullmatch(r"[a-z0-9-]+", service):
        raise HTTPException(400, "bad alert or service name")
    return alert, service


@app.post("/evidence")
def get_evidence(req: dict):
    """The raw evidence block, for capturing eval scenarios."""
    return {"evidence": evidence.gather(*_checked(req))}


@app.post("/triage")
def run_triage(req: dict):
    alert, service = _checked(req)
    return triage(alert, service, req.get("runbooks", []), req.get("rule"),
                  evidence.gather(alert, service), PROVIDERS)
