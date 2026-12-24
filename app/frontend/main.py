"""Frontend: a tiny HTML page that calls the API. It is the user-facing entry point."""
import logging
import os

import httpx
from fastapi import Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app_common import create_app, log_event

API_URL = os.getenv("API_URL", "http://localhost:8000")
# Connection: close so calls spread over all api pods (Services balance per connection, not
# per request); with keep-alive, an api canary pod would never see traffic.
api = httpx.Client(base_url=API_URL, timeout=5, headers={"Connection": "close"})

app = create_app()


@app.get("/readyz")
def readyz():
    # only checks itself: tying readiness to the API would cascade one outage into two
    return {"status": "ready"}


@app.get("/", response_class=HTMLResponse)
def home(response: Response):
    try:
        r = api.get("/orders/stats")
        r.raise_for_status()
        s = r.json()
        stats = f"{s['by_status'].get('done', 0):,} done, {s['queue_depth']:,} waiting"
    except httpx.HTTPError as exc:
        log_event("api call failed", logging.ERROR, error=str(exc))
        response.status_code = 502
        stats = "API unavailable"
    return f"""<!doctype html><title>Demo shop</title>
<body style='font-family:sans-serif;max-width:40em;margin:2em auto'>
<h1>Demo shop</h1><p>Orders: {stats}</p>
<form method="post" action="/order"><button>Place order</button></form>"""


@app.post("/order")
def order():
    try:
        api.post("/orders", params={"item": "widget"}).raise_for_status()
    except httpx.HTTPError as exc:
        log_event("order via api failed", logging.ERROR, error=str(exc))
        return Response("Order failed: API unavailable", status_code=502)
    return RedirectResponse("/", status_code=303)
