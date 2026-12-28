"""The parts of the demo that decide something, checked against a recorded run."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import demo  # noqa: E402

RUN = Path(__file__).parent.parent / "docs/test-evidence/runs/latency-3"
LOG = [json.loads(line) for line in (RUN / "audit.jsonl").read_text().splitlines()]


def test_a_recorded_repair_reads_as_alert_decision_fix_verified():
    told = [demo.describe(e) for e in LOG if e["service"] == "api"]
    assert [t[0] for t in told if t] == ["ALERT", "DECISION", "FIX", "VERIFIED"]


def test_usable_again_is_the_first_good_load_after_the_last_bad_one():
    assert demo.usable_again([(1, True, 0.1), (2, True, 0.1)]) is None            # never broken
    assert demo.usable_again([(1, True, 0.1), (2, False, 2.0)]) is None           # still broken
    assert demo.usable_again([(1, False, 2.0), (2, True, 0.1), (3, False, 2.0), (4, True, 0.1), (5, True, 0.1)]) == 4


def test_the_engines_cooldown_and_hourly_limit_stop_a_demo():
    def act(ts, service):
        return {"ts": ts, "event": "action_started", "service": service}
    assert demo.engine_limits([], 10_000) is None
    assert "waits 10 minutes" in demo.engine_limits([act(9_900, "api")], 10_000)
    assert demo.engine_limits([act(9_000, "api")], 10_000) is None
    assert "5 of its 6" in demo.engine_limits([act(9_000 + i, "worker") for i in range(5)], 10_000)
