"""Short-lived lookup references. They constrain target lookup, never authorize input."""
from collections import OrderedDict
from secrets import token_hex
from time import perf_counter as clock


def normalized(label):
    return " ".join(label.casefold().split())


class Anchors:
    def __init__(self):
        self.items = OrderedDict()
        self.last_preview = None

    def preview(self,stream,region,jpeg):
        from .preview_target import Preview
        view=Preview(stream,region,jpeg)
        self.last_preview=view
        return dict(anchor=view.token,width=view.size[0],height=view.size[1])

    def reference(self,stream,step):
        if self.last_preview is None:
            raise ValueError("Zunächst einen sichtbaren Bildausschnitt mit preview=true prüfen.")
        self.last_preview.check(stream,step)
        return self.last_preview

    def prune(self):
        while self.items and (len(self.items) > 128 or next(iter(self.items.values()))[0] <= clock()):
            self.items.popitem(last=False)

    def issue(self, stream, targets, source, region):
        out = []
        for t in targets:
            box = t.get("box")
            if not box or not t.get("label"):
                out.append(t)
                continue
            ref = token_hex(8)
            self.items[ref] = (clock()+45, stream["window"], stream["generation"], source,
                               normalized(t["label"]), t.get("role"), tuple(box),
                               tuple(region) if region else None)
            out.append(dict(t, anchor=ref))
        self.prune()
        return out

    def consume(self, stream, step):
        self.restrict(stream, step)
        if self.items.pop(step["anchor"], None) is None:
            raise ValueError("Zielreferenz bereits verwendet.")

    def restrict(self, stream, step):
        if step.get("via")=="preview":
            self.reference(stream,step)
            return step,None
        self.prune()
        item = self.items.get(step["anchor"])
        if item is None:
            raise ValueError("Zielreferenz abgelaufen. Erneut inspizieren.")
        _, window, generation, source, label, role, box, region = item
        if (window != stream["window"] or generation != stream["generation"] or
                label != normalized(step["target"]) or step.get("via","auto") not in ("auto", source)
                or ("region" in step and tuple(step["region"]) != region)):
            raise ValueError("Zielreferenz passt nicht zur Aufnahme. Erneut inspizieren.")
        exact = dict(step, via=source)
        if region:
            exact["region"] = list(region)
        return exact, (role, box)


def check_match(expected, current):
    if expected is None:
        return
    role, box = expected
    if (current.get("role") != role or len(current.get("box", ())) != 4
            or any(abs(x - y) > 2 for x, y in zip(current["box"], box))):
        raise ValueError("Ziel hat sich verschoben oder geändert. Erneut inspizieren.")
