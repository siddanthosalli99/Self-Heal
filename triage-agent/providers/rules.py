"""Rule-based fallback, always available: the same alert -> runbook mapping the engine uses (rules.yaml).

It doesn't diagnose anything; it is the floor the AI providers are measured against.
"""


def triage(alert, service, rule):
    rb = rule or {"runbook": "none", "service": service}
    return {"summary": f"{alert} on {service}: rules.yaml mapping, no diagnosis.",
            "root_cause": "unknown (rule-based, no diagnosis)", "evidence": [],
            "confidence": 0.5, "runbook": rb["runbook"], "service": rb["service"]}
