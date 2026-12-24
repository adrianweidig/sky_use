"""Execute a single guarded action and verify the requested visible result."""
import time

from .grounding import normalize
from .decision import Decision
from .types import Action


class Execution:
    def __init__(self, native, observer, grounding, safety, settings, goal, task=None):
        self.native, self.observer = native, observer
        self.task = task
        self.grounding, self.safety, self.settings = grounding, safety, settings
        self.goal = goal

    def visible(self, label):
        return any(normalize(e.label)==normalize(label) for source in ("controls","ocr")
                   for e in self.observer.elements(source))

    def run(self, action: Action, apply=False):
        self.native.check()
        self.safety.category(action)
        if action.action == "focus":
            self.safety.context(self.native.context(action.window)["app"])
            if not apply:
                return {"status":"preview", "window":action.window}
            self.native.activity("focus")
            switched = self.native.focus(action.window)
            if not self.observer.snapshot(timeout=5, generation=switched["generation"]):
                raise RuntimeError("Livebild des neuen Fensters fehlt.")
            if not switched.get("foreground") or switched.get("window") != action.window:
                raise RuntimeError("Fensterwechsel nicht bestätigt.")
            return {"status":"verified", "verified":True, "window":action.window}
        if action.expect and self.visible(action.expect):
            return {"status":"already_visible", "verified":True}
        target = None
        if action.action in ("click","double","move","wheel","type"):
            target = self.grounding.resolve(action.target, action.region)
        self.safety.check(action, target.label if target else "", apply=apply)
        if target and target.source == "vision" and apply:
            if self.settings.decision_mode != "model":
                raise RuntimeError("Visuelles Ziel benötigt eine Modellprüfung.")
            image, bounds = self.observer.image()
            bx, by, bw, bh = bounds
            x, y, w, h = target.box
            box = [round((x-bx)*1000/bw), round((y-by)*1000/bh),
                   round((x+w-bx)*1000/bw), round((y+h-by)*1000/bh)]
            if not all(0 <= v <= 1000 for v in box):
                raise RuntimeError("Visuelles Ziel liegt außerhalb des Bildes.")
            verify = Decision(self.settings).verify_target
            args = (self.goal, target.label, box, image)
            if not (self.task.call(verify,*args) if self.task else verify(*args)):
                raise RuntimeError("Visuelles Ziel wurde nicht hinreichend bestätigt.")
            x,y = target.center
            fresh = self.native.call("compare", x=x, y=y, radius=46)
            if fresh["change"] >= .025 or fresh["contrast"] < 12:
                raise RuntimeError("Visuelles Ziel hat sich verändert oder ist nicht eindeutig sichtbar.")
        if not apply:
            return {"status":"preview", "target":target.label if target else action.key}
        self.native.activity(action.action)
        self.native.check()
        before = self.observer.snapshot(timeout=1)
        if action.action == "wait":
            time.sleep(min(.25,self.settings.settle_timeout_s))
        elif action.action == "key":
            codes = self._keycodes(action.key)
            self.native.call("keyboard", codes=codes)
        elif action.action == "type":
            x,y = target.center
            self.native.call("send", kind="click", x=x, y=y)
            self.native.check()
            self.native.call("keyboard", text=action.text)
        else:
            x,y = target.center
            self.native.call("send", kind=action.action, x=x, y=y, ticks=action.ticks)
        end = time.monotonic() + self.settings.settle_timeout_s
        while time.monotonic() < end:
            self.native.check()
            if action.expect:
                if self.visible(action.expect):
                    return {"status":"verified", "verified":True}
            else:
                snap = self.observer.snapshot(after=before.frame if before else 0, timeout=.2)
                if snap and snap.change >= self.settings.delta_threshold:
                    return {"status":"changed", "verified":False}
            time.sleep(.04)
        return {"status":"unverified", "verified":False}

    @staticmethod
    def _keycodes(key):
        from .safety import KEYS
        key = key.casefold()
        if key not in KEYS:
            raise ValueError("Taste gesperrt.")
        table={"enter":13,"tab":9,"escape":27,"left":37,"up":38,"right":39,"down":40,
               "home":36,"end":35,"pageup":33,"pagedown":34,"backspace":8}
        if key in table:
            return [table[key]]
        mods, char = key.split("+")
        return [16 if mods=="shift" else 17, 9 if char=="tab" else ord(char.upper())]
