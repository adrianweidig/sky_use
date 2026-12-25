"""Wait for a specific local observation between inputs. No model or image export."""
from time import perf_counter as clock
from .anchors import normalized
from .feedback import identity, inside, invalid_dimensions
from .frames import RegionStream
from .live_scope import permitted_size, whole_preview


def validate_label(step, *, accessibility):
    box = step.get("region")
    target = step.get("target")
    timeout = step.get("timeout_ms", 1500)
    if (set(step) - {"action", "target", "via", "region", "timeout_ms"}
            or step.get("via", "ocr") not in ("ocr", accessibility)
            or not isinstance(target, str) or not target.strip() or len(target) > 200
            or not target.isprintable()
            or type(box) is not list or len(box) != 4 or invalid_dimensions(box)
            or box[2] * box[3] > 4_000_000 and not permitted_size(box)
            or type(timeout) is not int or not 1 <= timeout <= 5000):
        raise ValueError(f"wait_label erfordert target, region und optional via=ocr oder {accessibility}, timeout_ms 1–5000.")


class LabelStop(ValueError):
    def __init__(self, reason, step, checks, frame):
        super().__init__({"timeout": "Beschriftung nicht rechtzeitig bestätigt.",
                          "ambiguous": "Beschriftung mehrfach sichtbar.",
                          "uncertain": "Texterkennung zu unsicher.",
                          "unavailable": "Beschriftung im Zielfenster nicht mehr sicher prüfbar."}[reason])
        self.details = dict(stopped=True, code="label_"+reason, failed_step=step,
                            verification=dict(matched=False, checks=checks, frame=frame),
                            next="Folge beendet. Sichtbaren Stand und ausgeführte Schritte prüfen. Keine Eingabe wiederholen.")


class LabelGate:
    """Bind all intermediate checks in this plan to one live, foreground window."""
    def __init__(self, plan, state, scan, advance, stopped, dll=None):
        self.state, self.scan = state, scan
        self.dll = dll
        self.advance, self.stopped = advance, stopped
        if any(s.get("action") == "focus" for s in plan):
            raise ValueError("Fensterwechsel vor einem Plan mit wait_label separat ausführen.")
        initial = state()
        self.binding = identity(initial)
        size = self.binding[2][2:]
        for item in plan:
            if item.get("action") == "wait_label":
                box = item["region"]
                if ((tuple(box[2:]) == size and not whole_preview(initial, box))
                        or not inside(box, (0, 0, *size))):
                    raise ValueError("wait_label benötigt einen Teilbereich des aktuellen Fensters.")

    def check(self):
        current = self.state()
        if self.stopped() or identity(current) != self.binding:
            raise RuntimeError("Aufnahme unterbrochen.")
        return current["frames"]

    def wait(self, step, pos, after):
        # The previous action may already have caused a repaint. Do not lose
        # that frame on damage-driven desktops. Never re-send an action.
        start = clock()
        until = start + step.get("timeout_ms", 1500) / 1000
        source = step.get("via", "ocr")
        text = normalized(step["target"])
        last = after or 0
        checks = skipped = 0
        box = step["region"]
        view = before = None
        try:
            if source=="ocr" and self.dll is not None and box[2]*box[3]<=1_000_000:
                # An exact, local, one-frame negative cache. No resizing or
                # thresholds: even one changed pixel gets a new OCR pass.
                view = RegionStream(self.dll,self.binding[1],box)
                if hasattr(view,"repaint_only"):
                    view.repaint_only=True
            while clock() < until:
                head = self.check()
                if head <= last:
                    self.advance(last, max(0, min(.05, until-clock())))
                    continue
                pixels = view.next() if view is not None else None
                if pixels is not None and view.frame >= head and before is not None and pixels==before:
                    last = view.frame
                    skipped += 1
                    continue
                rows, frame = self.scan(box, source)
                checks += 1
                newest = self.check()
                if type(frame) is not int or frame < head or frame > newest:
                    raise LabelStop("unavailable", pos, checks, last)
                last = frame
                if clock() > until:
                    break
                hits = [r for r in rows if normalized(r["label"]) == text]
                if len(hits) > 1:
                    raise LabelStop("ambiguous", pos, checks, last)
                if hits:
                    if not hits[0].get("confidence", 100) >= 50:
                        raise LabelStop("uncertain", pos, checks, last)
                    return dict(action="wait_label", applied=False, matched=True, matches=1,
                                source=source, frame=frame, checks=checks, ocr_skipped=skipped, window=self.binding[0],
                                elapsed_ms=round((clock()-start)*1000, 2))
                # OCR can acquire a newer image than our sample. Never cache
                # a negative answer against a different frame's pixels.
                before = bytes(pixels) if pixels is not None and view.frame==frame else None
            self.check()
            raise LabelStop("timeout", pos, checks, last)
        except LabelStop:
            raise
        except Exception:
            if self.stopped():
                raise RuntimeError("Manuelle Übernahme oder Stopp.") from None
            raise LabelStop("unavailable", pos, checks, last) from None
