"""Deterministic labels first, licensed visual grounding only when necessary."""
from .types import Element
from .visual import locate_image


def normalize(s):
    return " ".join(s.casefold().split())


def parse_box(value, bounds):
    if value.get("not_found") is True:
        return None
    if "box" in value:
        box = value["box"]
        if not isinstance(box, list) or len(box) != 4:
            raise ValueError("Ungültige Grounding-Box.")
        x1, y1, x2, y2 = box
        if x2 <= x1 or y2 <= y1:
            raise ValueError("Grounding lieferte eine leere Box.")
    elif "x" in value and "y" in value:
        x1 = x2 = value["x"]
        y1 = y2 = value["y"]
    else:
        raise ValueError("Grounding lieferte kein Ziel.")
    if (any(type(v) is not int or not 0 <= v <= 1000 for v in (x1,y1,x2,y2))
            or x2 < x1 or y2 < y1):
        raise ValueError("Grounding-Koordinaten außerhalb des Bildes.")
    x,y,w,h = bounds
    l, t = x + round(x1*w/1000), y + round(y1*h/1000)
    r, b = x + round(x2*w/1000), y + round(y2*h/1000)
    # Keep even point responses inside the capture bounds.
    l, t = min(l, x+w-1), min(t, y+h-1)
    return (l,t,max(1,r-l),max(1,b-t))


class Grounding:
    def __init__(self, observer, settings, dom=None, task=None):
        self.observer, self.settings, self.dom = observer, settings, dom
        self.task = task

    def resolve(self, target, region=None):
        if not target.strip():
            raise ValueError("Zielbeschreibung fehlt.")
        # DOM supplies contextual labels; UIA gives physical window coordinates.
        dom_match=self.dom.matching(target) if self.dom else []
        for source in ("controls", "ocr"):
            matches = [e for e in self.observer.elements(source, region)
                       if normalize(e.label) == normalize(target)]
            if len(matches) > 1:
                raise ValueError("Ziel mehrfach sichtbar. Ausschnitt eingrenzen.")
            if matches:
                e=matches[0]
                return Element(e.label,e.box,"dom+"+source if dom_match else source,e.role)
        if self.settings.grounding is None:
            raise ValueError("Ziel über UIA und OCR nicht gefunden. Kein Bildlokalisierungsdienst konfiguriert.")
        image, bounds = self.observer.image(region)
        locate = self.task.call if self.task else lambda fn, *args: fn(*args)
        value = locate(locate_image, self.settings.grounding, target, image)
        box = parse_box(value, bounds)
        if box is None:
            raise ValueError("Ziel im Bild nicht gefunden.")
        return Element(target, box, "vision")
