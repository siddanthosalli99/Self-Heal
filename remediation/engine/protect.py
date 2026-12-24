"""Services outside the demo: who opted in, how far the healer may go, and what is really broken.

The contract is docs/healing-contract.md in the Launchpad repo. Settings are labels and annotations, on the service's own
Rollout or on an enrolment ConfigMap for apps that Launchpad didn't create. Only Launchpad's GitOps repo writes them.
"""
from dataclasses import dataclass

PREFIX = "selfheal.launchpad"
LEVELS = ("watch", "ask", "auto")   # explain only | wait for a click | run low-risk fixes
BUDGET = "ServiceErrorBudgetBurn"   # about the last hours, not about now


@dataclass(frozen=True)
class Settings:
    level: str = "watch"
    kind: str = ""
    runbooks: tuple = ()          # empty = every fix that fits this kind of service
    max_replicas: int = 1
    depends_on: tuple = ()        # "namespace/name"
    problem: str = ""             # why a setting could not be used
    ai: bool = False              # may its logs and events go to the AI adviser?


# The demo has no labels. What its services need is written here, with the names its own alerts use
DEMO = {"frontend": Settings("auto", depends_on=("api",))}


def full_name(name):
    """Launchpad's services live in svc-<name>. Any other app is named with its namespace."""
    return name if "/" in name else f"svc-{name}/{name}"


def read(labels, annotations):
    """Settings, or None if the service has not opted in. Anything missing or strange means watch."""
    labels, annotations = labels or {}, annotations or {}
    if labels.get(f"{PREFIX}/enabled") != "true":
        return None
    note = lambda key: str(annotations.get(f"{PREFIX}/{key}", "")).strip()   # noqa: E731
    names = lambda key: tuple(x.strip() for x in note(key).split(",") if x.strip())   # noqa: E731
    level, problem = note("level") or "watch", ""
    if level not in LEVELS:
        level, problem = "watch", f"unknown level {level[:20]!r}"
    replicas = note("max-replicas") or "1"
    if not (replicas.isdecimal() and 1 <= int(replicas) <= 10):
        level, problem, replicas = "watch", f"max-replicas {replicas[:20]!r} is not a number from 1 to 10", "1"
    return Settings(level, labels.get(f"{PREFIX}/kind", ""), names("runbooks"), int(replicas),
                    tuple(map(full_name, names("depends-on"))), problem, note("ai") == "true")


def find_cause(service, settings_of, troubles, seen=()):
    """Follow the alerts to what is really broken. Returns ("store", service, store), ("dependency", service) or None.

    `troubles(service)` lists its alerts, also those that have just begun: [(alert name, store or None)]. The deepest broken
    dependency wins, because everything above it fails for that reason."""
    store = next((store or "store" for name, store in troubles(service) if name == "ServiceStoreDown"), None)
    if store:
        return "store", service, store
    settings = settings_of(service)
    for needed in settings.depends_on if settings else ():
        if needed in (service, *seen):        # a circle: nobody is below anybody
            continue
        if any(name != BUDGET for name, _ in troubles(needed)):
            deeper = find_cause(needed, settings_of, troubles, (service, *seen))
            return deeper or ("dependency", needed)
    return None
