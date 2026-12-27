"""The API when Valkey is broken (Postgres is faked)."""
import importlib.util
import socket
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "common"))
spec = importlib.util.spec_from_file_location("api_main", APP / "api" / "main.py")   # "main" is the frontend in test_faults
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


def test_stats_fail_fast_when_valkey_does_not_answer(monkeypatch):
    # Regression (live test 2026-12-23): the client's hidden retries made this hang for up to a minute.
    rows = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchall=lambda: [("done", 1)]))
    monkeypatch.setattr(api, "db", lambda: nullcontext(rows))
    with socket.create_server(("127.0.0.1", 0)) as silent:        # accepts connections, never replies
        api.queue.connection_pool.connection_kwargs.update(host="127.0.0.1", port=silent.getsockname()[1])
        start = time.time()
        assert TestClient(api.app).get("/orders/stats").status_code == 503
    assert time.time() - start < 5                                 # the frontend's own timeout


def test_an_item_that_postgres_cannot_store_is_the_callers_mistake(monkeypatch):
    # It was a 500, so anybody could raise the error rate, and with it the alert that restarts the api.
    def refuse(*_):
        raise api.psycopg.DataError("PostgreSQL text fields cannot contain NUL (0x00) bytes")
    monkeypatch.setattr(api, "db", lambda: nullcontext(SimpleNamespace(execute=refuse)))
    assert TestClient(api.app).post("/orders", params={"item": "a\0b"}).status_code == 422
