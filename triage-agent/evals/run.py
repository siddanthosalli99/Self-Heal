"""Score providers on the recorded scenarios: right runbook + service, root cause, time, tokens.

    set -a; . ./.env; set +a      # GROQ_API_KEY=... (the .env file is gitignored)
    .venv/bin/python triage-agent/evals/run.py --providers groq,ollama,rules --runs 3

Model answers are cached in evals/.cache (gitignored), keyed by run number: run 1-3 are real calls,
re-running the script costs no quota. Raw results go to evals/results/<date>.jsonl.
"""
import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import yaml

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from agent.triage import triage  # noqa: E402
from providers.llm import LLM  # noqa: E402

REPO = HERE.parents[1]


def load_catalog():
    books = [yaml.safe_load(f.read_text()) for f in sorted((REPO / "remediation/runbooks").glob("*.yaml"))
             if f.name != "rules.yaml"]
    rules = yaml.safe_load((REPO / "remediation/runbooks/rules.yaml").read_text())
    return [{k: b[k] for k in ("id", "description", "risk", "targets")} for b in books], rules


def score(s, r):
    right_fix = [r["runbook"], r["service"] if r["runbook"] != "none" else ""] in s["expect"]
    right_cause = any(w.lower() in r["root_cause"].lower() for w in s["root_cause"])
    return right_fix, right_cause


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--providers", default="groq,rules")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--pause", type=float, default=20.0, help="seconds between model calls (free-tier per-minute limits)")
    ap.add_argument("--evidence", default="evidence", help="folder with the recorded evidence")
    args = ap.parse_args()
    recorded = HERE / args.evidence
    catalog, rules = load_catalog()
    scenarios = [s for s in yaml.safe_load((HERE / "scenarios.yaml").read_text()) if (recorded / f"{s['id']}.txt").exists()]
    out = HERE / "results" / f"{time.strftime('%F')}.jsonl"
    out.parent.mkdir(exist_ok=True)
    totals = defaultdict(lambda: defaultdict(float))
    with out.open("a") as f:
        for name in args.providers.split(","):
            chain = [] if name == "rules" else [LLM(name, max_calls_per_day=500, timeout=120, cache_dir=HERE / ".cache")]
            for s in scenarios:
                evidence = (recorded / f"{s['id']}.txt").read_text()
                r_alert = rules.get(s["alert"])
                rule = {"runbook": r_alert["runbook"], "service": r_alert.get("service", s["service"])} if r_alert else None
                for run in range(1 if name == "rules" else args.runs):
                    r = triage(s["alert"], s["service"], catalog, rule, evidence, chain, cache_key=f"run{run}")
                    own = name == "rules" or r["provider"] != "rules"       # a fallback answer doesn't count for the model
                    fix, cause = score(s, r) if own else (False, False)
                    t = totals[name]
                    t["n"] += 1
                    t["fix"] += fix
                    t["cause"] += cause
                    t["errors"] += not own
                    t["seconds"] += r["seconds"]
                    t["tokens"] += r["tokens"]
                    t[f"fix:{s['id']}"] += fix
                    t[f"n:{s['id']}"] += 1
                    f.write(json.dumps({"provider": name, "scenario": s["id"], "run": run, "right_fix": fix,
                                        "right_cause": cause, **r}) + "\n")
                    print(f"{name:7} {s['id']:20} run{run} fix={'Y' if fix else 'n'} cause={'Y' if cause else 'n'} "
                          f"-> {r['runbook']} {r['service']} ({r['seconds']} s, {r['tokens']} tok){' FALLBACK' if not own else ''}",
                          flush=True)
                    if chain and r["seconds"] > 0.5:    # a real call, not a cache hit
                        time.sleep(args.pause)
    print("\n| Approach | Right fix | Right root cause | Failed calls | Avg time | Avg tokens |\n|---|---|---|---|---|---|")
    for name, t in totals.items():
        n = t["n"]
        print(f"| {name} | {t['fix'] / n:.0%} | {t['cause'] / n:.0%} | {int(t['errors'])} | {t['seconds'] / n:.1f} s | {t['tokens'] / n:.0f} |")
    print("\nRight fix per scenario:\n| Scenario | " + " | ".join(totals) + " |\n|---|" + "---|" * len(totals))
    for s in scenarios:
        print(f"| {s['id']} | " + " | ".join(f"{int(t['fix:' + s['id']])}/{int(t['n:' + s['id']])}" for t in totals.values()) + " |")
    print(f"\nRaw results: {out}")


if __name__ == "__main__":
    main()
