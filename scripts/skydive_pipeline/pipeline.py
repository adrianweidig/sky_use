"""Orchestrates event observation, grounding, decisions and guarded execution."""
import json
import time

from .browser import BrowserDOM
from .decision import Decision
from .execution import Execution
from .grounding import Grounding
from .native import Native
from .observer import Observer
from .planner import Planner
from .safety import Safety, SafetyBlock
from .types import Action, Plan


class Pipeline:
    def __init__(self, settings, native=None, approve=None, observer_factory=None, task=None):
        self.settings = settings
        self.task = task
        self.native = native or Native(settings.appearance)
        self.observer_factory = observer_factory or Observer
        self.safety = Safety(approve)

    def classify(self, goal, action, image):
        classify = Decision(self.settings).classify
        if self.task:
            return self.task.call(classify, goal, action, image, context=self.task.context())
        return classify(goal, action, image)

    def plan(self, goal, image, reason="initial"):
        plan = Planner(self.settings).plan
        if self.task:
            reason += "\nSession context: " + json.dumps(self.task.context(), ensure_ascii=False)
            return self.task.call(plan, goal, image, reason=reason)
        return plan(goal, image, reason=reason)

    def decide(self, goal, action, observer):
        """Reclassify WAIT only after a relevant change, with a bounded deadline."""
        image, _ = observer.image()
        state, scores = self.classify(goal, action, image)
        if state != "WAIT":
            return state, scores
        first = observer.snapshot(timeout=1)
        if first is None:
            return state, scores
        frame = first.frame
        deadline = time.monotonic() + self.settings.settle_timeout_s
        while time.monotonic() < deadline:
            self.native.check()
            snap = observer.snapshot(after=frame, timeout=min(.2, max(0, deadline-time.monotonic())))
            if not snap:
                continue
            frame = snap.frame
            if snap.change >= self.settings.delta_threshold:
                image, _ = observer.image()
                return self.classify(goal, action, image)
        return state, scores

    def run(self, window, goal, steps=None, apply=False):
        observer = dom = None
        results = []
        try:
            plan = Plan.model_validate({"steps":steps}) if steps is not None else None
            if plan and len(plan.steps)>self.settings.max_steps:
                raise ValueError("Schrittlimit überschritten.")
            if apply:
                self.safety.context(self.native.context(window)["app"])
                if plan:
                    for action in plan.steps:
                        if action.action == "focus":
                            self.safety.context(self.native.context(action.window)["app"])
                        self.safety.authorize(action)
            if self.settings.decision_mode=="model":
                from .connection import require_input
                require_input(self.settings,"image")
            if plan is None and not self.settings.planner:
                raise ValueError("Für automatische Planung einen Planungsdienst verbinden oder steps übergeben.")
            self.native.open(window, activate=apply)
            if apply:
                self.native.arm()
            observer = self.observer_factory(self.native).start()
            if not observer.snapshot(timeout=5):
                raise RuntimeError("Kein Livebild verfügbar.")
            if self.settings.browser_cdp:
                dom = BrowserDOM(self.settings.browser_cdp, self.settings.browser_url)
            grounding = Grounding(observer, self.settings, dom, self.task)
            execute = Execution(self.native, observer, grounding, self.safety, self.settings, goal, self.task)
            generated = plan is None
            if generated:
                self.native.activity("plan")
                image, _ = observer.image()
                plan = self.plan(goal, image)
            if len(plan.steps)>self.settings.max_steps:
                raise ValueError("Schrittlimit überschritten.")
            index = 0
            recovered = False
            history = []

            def recover():
                self.native.activity("plan")
                image, _ = observer.image()
                reason = ("Unexpected UI state. Do not repeat completed actions unless required. "
                          "Previously completed actions: " + json.dumps(history, ensure_ascii=False))
                revised = self.plan(goal, image, reason=reason)
                if len(revised.steps) + len(results) > self.settings.max_steps:
                    raise ValueError("Schrittlimit bei der Neuplanung überschritten.")
                return revised

            while True:
                while index < len(plan.steps):
                    action = plan.steps[index]
                    self.native.check()
                    # Safety is independent of model classification.
                    self.safety.precheck(action, apply)
                    if self.settings.decision_mode == "model":
                        self.native.activity("decision")
                        state, scores = self.decide(goal, action, observer)
                        self.native.check()
                        if state == "DONE":
                            return {"status":"DONE", "steps":results}
                        if state == "REPLAN" and generated and not recovered and len(results)<self.settings.max_steps:
                            plan, index, recovered = recover(), 0, True
                            continue
                        if state != "ACT":
                            return {"status":state, "scores":scores, "steps":results}
                    r = execute.run(action, apply)
                    if self.task and apply and action.action!="wait" and r["status"]!="already_visible":
                        self.task.progress([{"action":action.action,"applied":True}])
                    results.append(r)
                    if apply and r["status"] in ("unverified", "changed"):
                        # The action may have taken effect. Never retry it automatically.
                        return {"status":"REPLAN", "reason":"Wirkung nicht eindeutig bestätigt.", "steps":results}
                    history.append({"action":action.action, "target":action.target,
                                    "expect":action.expect, "result":r["status"]})
                    index += 1
                if apply and self.settings.decision_mode == "model":
                    self.native.activity("verify")
                    image, _ = observer.image()
                    state, scores = self.classify(goal, Action(action="wait"), image)
                    self.native.check()
                    if state == "REPLAN" and generated and not recovered and len(results)<self.settings.max_steps:
                        plan, index, recovered = recover(), 0, True
                        continue
                    return {"status":state if state in ("DONE", "WAIT", "SAFETY_BLOCK") else "REPLAN",
                            "scores":scores, "steps":results}
                break
            return {"status":"STEPS_COMPLETE" if apply else "PREVIEW", "steps":results}
        except SafetyBlock as exc:
            return {"status":"SAFETY_BLOCK", "reason":str(exc), "steps":results}
        except (ValueError, RuntimeError) as exc:
            return {"status":"REPLAN", "reason":str(exc), "steps":results}
        finally:
            if dom:
                dom.close()
            if observer:
                observer.close()
            self.native.close()
