"""What the engine does for services outside the demo. A part of Engine, in its own file.

alert -> opted in? -> what is really broken? -> level: explain (watch), ask (ask) or repair (auto)
"""
import re
import time

import protect


class Outside:
    def settings(self, service):
        """What the service allows right now. Kubernetes gives no answer: watch, so nothing is changed."""
        if "/" not in service:
            return protect.DEMO.get(service, protect.Settings("auto"))
        try:
            return self.ops.settings(service)
        except Exception as exc:
            return protect.Settings(problem=f"its settings can't be read ({type(exc).__name__})")

    def not_allowed(self, rb, service, approved=True):
        """Why this service doesn't allow this runbook now, or None. Read fresh every time."""
        s = self.settings(service)
        if s is None:
            return f"{service} has not opted in"
        if s.level == "watch":
            return f"{service} is on watch" + (f": {s.problem}" if s.problem else "")
        if s.level == "ask" and not approved:
            return f"{service} wants to be asked first"
        if s.runbooks and rb.id not in s.runbooks:
            return f"{service} doesn't allow {rb.id}"
        if s.kind not in rb.kinds:
            return f"{rb.id} doesn't fit a service of kind {s.kind or 'unknown'}"
        return None

    def replica_limit(self, rb, service):
        s = self.settings(service) if "/" in service else None
        return min(rb.max_replicas, s.max_replicas) if s else rb.max_replicas

    def cause(self, service):
        """What is really broken, or None. Without Prometheus there is no cause to find, and check() stops the fix anyway."""
        try:
            return protect.find_cause(service, self.settings, self.ops.troubles)
        except Exception:
            return None

    def cause_or_look_again(self, service, needs):
        """The dependency's alert may be a few seconds behind."""
        cause = self.cause(service)
        if cause is None and needs:
            time.sleep(self.look_twice)
            cause = self.cause(service)
        return cause

    def tell(self, incident, text):
        """Tell a human, and write down that they were told."""
        self.ops.notify(text)
        self.audit("told", incident=incident, text=text)

    def handle_outside(self, incident, alert, service, status):
        ids = dict(incident=incident, alert=alert, service=service)
        if not re.fullmatch(r"Service[A-Za-z]+", alert) or not re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+", service):
            self.audit("blocked", reason="not one of our alerts, or a strange name", **{k: str(v)[:80] for k, v in ids.items()})
            return "blocked"
        self.audit("alert_received", status=status, **ids)
        if status != "firing" or alert == protect.BUDGET:
            return "ignored"
        settings = self.settings(service)
        if settings is None:
            self.audit("not_opted_in", **ids)
            return "not_opted_in"
        if alert == "ServiceStoreDown":
            return self.leave(ids, "Its own database or queue is down. No runbook repairs that.")
        cause = self.cause_or_look_again(service, settings.depends_on)
        if cause and cause[0] == "store":
            whose = "its own" if cause[1] == service else f"the one of {cause[1]}"
            return self.leave(ids, f"The cause is {cause[2]} ({whose}), which is down. Restarting {service} can't help.",
                              cause=cause[1])
        if cause and (done := self.wait_for(ids, cause[1])):
            return done
        if alert == "ServiceCrashLooping":
            return self.crash_loop(ids)
        # A repair that is already running, or a new version on trial, may settle this alert too. Acting now would disturb it
        for happening, why in ((self.repairing, "repair"), (self.on_trial, "trial")):
            if happening(service) and (done := self.wait_out(ids, happening, why)):
                return done
        rule = self.rules.get(alert)
        if not rule:
            return self.leave(ids, "Its container was killed, and Kubernetes has already restarted it."
                              if alert == "ServiceOutOfMemory" else "There is no runbook for this alert.")
        # The AI may explain, and it may send a fix past a human. It can never start one that the rules would not
        pick = (rule["runbook"], service)
        advice = self.ask_agent(incident, alert, service, pick, settings.depends_on) if settings.ai else None
        settings = self.settings(service)            # waiting for a dependency, or for the AI, can take minutes
        if settings and settings.level != "watch" and advice and advice["runbook"] != "none" \
                and (advice["runbook"], advice["service"]) != pick:
            return self.propose(incident, alert, advice["runbook"], advice["service"], alert_service=service,
                                force_approval=True, fallback=None if settings.level == "ask" else pick)
        if settings and settings.level == "watch":
            why = f" ({settings.problem})" if settings.problem else ""
            return self.leave(ids, f"It is on watch{why}, so nothing is changed. The fix would be {rule['runbook']}.",
                              would=rule["runbook"])
        return self.propose(incident, alert, rule["runbook"], service, force_approval=bool(settings and settings.level == "ask"))

    def leave(self, ids, why, **more):
        """Change nothing, and say why."""
        self.audit("left_alone", why=why, **ids, **more)
        self.tell(ids["incident"], f":eyes: {ids['alert']} on {ids['service']}: {why} Needs a human.")
        return "left_alone"

    def wait_for(self, ids, cause):
        """A service this one needs is broken. That one has its own alert, so this one only waits.
        None = the other is fine again and this one still isn't, so it has a problem of its own."""
        service = ids["service"]
        self.audit("waiting_for", cause=cause, **ids)
        if self.settings(cause) is None:
            return self.leave(ids, f"The cause is {cause}, which has not opted in. Restarting {service} can't help.", cause=cause)
        end, fine_since = time.time() + self.wait_for_dependency, None
        while time.time() < end:
            time.sleep(self.poll)
            if not self.maybe_firing(ids["alert"], service):
                self.audit("resolved", by=f"{cause} works again", **ids)
                return "resolved"
            fine_since = None if self.cause(service) else fine_since or time.time()
            if fine_since and time.time() - fine_since >= self.clear:
                return None
        return self.leave(ids, f"The cause is {cause}, and it is still broken after {self.wait_for_dependency // 60} minutes.",
                          cause=cause)

    def repairing(self, service):
        with self.lock:
            return service in self.busy

    def on_trial(self, service):
        """Is a new version being tried? Argo Rollouts watches it, and goes back by itself if it is bad."""
        try:
            return self.ops.rollout_in_progress(service)
        except Exception:
            return False         # no answer: check() and the last look before acting decide

    def wait_out(self, ids, happening, why):
        """Wait until it is over. None = it is over, and the alert still fires."""
        service = ids["service"]
        self.audit("waiting_out", on=why, **ids)
        end, over_since = time.time() + self.wait_for_dependency, None
        while time.time() < end:
            time.sleep(self.poll)
            if not self.maybe_firing(ids["alert"], service):
                by = "the repair that was already running helped" if why == "repair" else "the new version was settled"
                self.audit("resolved", by=by, **ids)
                return "resolved"
            over_since = None if happening(service) else over_since or time.time()
            if over_since and time.time() - over_since >= self.clear:
                return None
        return self.leave(ids, f"The {why} of this service is not over after {self.wait_for_dependency // 60} minutes.")

    def crash_loop(self, ids):
        """A new version that crashes is stopped by Argo Rollouts itself. The old one must not be touched meanwhile."""
        try:
            new = self.ops.rollout_in_progress(ids["service"])
        except Exception as exc:
            return self.leave(ids, f"It keeps crashing, and Kubernetes gives no answer ({type(exc).__name__}).")
        return self.leave(ids, "A new version keeps crashing. Argo Rollouts stops it by itself, and the old one keeps answering."
                          if new else "It keeps crashing, and Kubernetes restarts it each time. One more restart can't help.")
