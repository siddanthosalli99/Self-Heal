"""The engine's small API for a website: incidents, protection, and answers to open requests.

It only exists when API_TOKEN is set. It never returns approval links or their tokens.
READ_TOKEN opens the incidents only: it is for the public demo page, which must not be able to approve anything.
"""

import os
import re
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

SHOWN = 100  # incidents in one answer
# What an incident looks like after its last event of these kinds
STATES = {
    "alert_received": "looking",
    "waiting_for": "waiting",
    "waiting_out": "waiting",
    "action_started": "repairing",
    "verified": "healed",
    "resolved": "healed",
    "verify_failed": "needs_human",
    "action_failed": "needs_human",
    "stopped": "needs_human",
    "left_alone": "needs_human",
    "approval_requested": "asking",
    "approval_expired": "needs_human",
    "rejected": "rejected",
    "approved": "repairing",
    "blocked": "needs_human",
    "no_runbook": "needs_human",
    "dry_run": "needs_human",
}


def incidents(events, open_approvals, service=None):
    """The audit log as stories, newest first. Alerts that only ended, or that nobody opted in for, are no story."""
    found, newest = {}, {}
    for e in events:
        if not (key := e.get("incident")):
            continue
        if e["event"] == "alert_received":
            what = e.get("alert"), e.get("service")
            if e.get("status") != "resolved":
                newest[what] = key
            elif (old := found.get(newest.get(what))) and old["state"] in ("looking", "waiting", "needs_human"):
                old["state"] = "over"  # the alert ended, and it wasn't the healer
                old["events"].append({"ts": e["ts"], "event": "alert_ended"})
        i = found.setdefault(
            key,
            {
                "id": key,
                "started": e["ts"],
                "alert": e.get("alert"),
                "service": e.get("service"),
                "state": "looking",
                "approval": None,
                "events": [],
            },
        )
        i["events"].append({k: v for k, v in e.items() if k not in ("incident", "alert", "service")})
        i["state"] = STATES.get(e["event"], i["state"])
        if e["event"] == "approval_requested" and e.get("approval") in open_approvals:
            i["approval"] = {"id": e["approval"], "runbook": e["runbook"], "expires": e["expires"]}
    stories = [
        i
        for i in found.values()
        if i["events"][0].get("status") == "firing"
        and "not_opted_in" not in {e["event"] for e in i["events"]}
        and (service is None or i["service"] == service)
    ]
    return sorted(stories, key=lambda i: -i["started"])[:SHOWN]


def signed(request: Request, authorization: Annotated[str, Header()] = ""):
    names = ("API_TOKEN", "READ_TOKEN") if request.url.path == "/api/incidents" else ("API_TOKEN",)
    tokens = [token for name in names if (token := os.getenv(name, ""))]
    if not tokens:
        raise HTTPException(404)
    if not any(secrets.compare_digest(authorization.encode(), f"Bearer {token}".encode()) for token in tokens):
        raise HTTPException(401)


class Answer(BaseModel):
    approve: bool
    by: str = Field(min_length=1, max_length=80)


def router(engine):
    api = APIRouter(prefix="/api", dependencies=[Depends(signed)])

    @api.get("/incidents")
    def get_incidents(service: str | None = None):
        return incidents(engine.read_audit(), set(engine.approvals), service)

    @api.get("/protection/{namespace}/{name}")
    def protection(namespace: str, name: str):
        """What the engine itself reads and may do right now. This is what makes a "Protected" badge true."""
        if not all(re.fullmatch(r"[a-z0-9-]+", x) for x in (namespace, name)):
            raise HTTPException(422, "strange name")
        service = f"{namespace}/{name}"
        s = engine.settings(service)
        if s is None:
            return {"opted_in": False}
        try:
            may_change = bool(engine.ops.may_change(service))
        except Exception:
            may_change = None  # Kubernetes gives no answer
        return {
            "opted_in": True,
            "level": s.level,
            "problem": s.problem,
            "kind": s.kind,
            "runbooks": s.runbooks,
            "max_replicas": s.max_replicas,
            "depends_on": s.depends_on,
            "may_change": may_change,
        }

    @api.post("/approvals/{aid}")
    def answer(aid: str, body: Answer):
        result = engine.decide(aid, "", body.approve, by=body.by)
        if result == "invalid":
            raise HTTPException(404, "This request was answered already, or it has ended.")
        return {"result": result}

    return api
