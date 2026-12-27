"""The worker's loop, with Valkey and Postgres faked."""
import importlib.util
import sys
import threading
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "common"))
spec = importlib.util.spec_from_file_location("worker_main", APP / "worker" / "main.py")
worker = importlib.util.module_from_spec(spec)
with pytest.MonkeyPatch.context() as patch:
    patch.setattr(threading.Thread, "start", lambda self: None)   # the tests run the loop themselves
    spec.loader.exec_module(worker)


class Empty(BaseException):
    """Ends the endless loop."""


def test_a_job_that_is_no_order_does_not_end_the_worker(monkeypatch):
    # The exception ended the thread, while /readyz went on saying that all is well.
    jobs, finished, stored = [b"not a number", b"7"], [], []

    def take(*_, **__):
        if not jobs:
            raise Empty
        return jobs.pop(0)
    monkeypatch.setattr(worker, "queue", SimpleNamespace(blmove=take, lrem=lambda name, n, job: finished.append(job)))
    conn = SimpleNamespace(execute=lambda query, values: stored.append(values))
    monkeypatch.setattr(worker.psycopg, "connect", lambda dsn: nullcontext(conn))
    with pytest.raises(Empty):
        worker.work_loop()
    assert stored == [(7,)] and finished == [b"not a number", b"7"]
