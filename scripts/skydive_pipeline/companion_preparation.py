"""One local, read-only proposal for an open microphone turn."""
from __future__ import annotations

import re
from time import monotonic

from skyuse_pilot import Halt

from .anchors import normalized
from .local_commands import parse


def _binding(live):
    """Pin full-resolution BGRA inside the authorized crop, never the whole desktop."""
    state = live.state()
    if state.get("foreground") is not True:
        return None
    live.sample()
    if live.last_sample is None:
        return None
    region = tuple(live.opts.region)
    view = live.desktop.frames(list(region), size=region[2:])
    pixels = view.next()
    if (pixels is None or len(pixels) != 4 * region[2] * region[3]
            or type(view.frame) is not int or view.frame < 1
            or view.generation != live.generation):
        return None
    snapshot = bytes(pixels)
    if live.state().get("foreground") is not True:
        return None
    return (live.token, state["generation"], state["window"], tuple(state["bounds"]),
            region, live.sample_revision, live.opts.apply, snapshot)


class VoiceDraft:
    """No client input, authorization requests or visible pins until final recognition."""

    def __init__(self):
        self.requested = False
        self.discard()

    def discard(self):
        # Keep the tombstone. A dropped click must not become an ordinary
        # unanchored click through a later, more permissive parsing path.
        self.transcript = self.task = self.plan = self.point = self.anchor = None
        self.binding = self.lease = None
        self.expires = 0.

    def offer(self, live, transcript):
        from .companion_live import _GUIDE, locate, printable, spoken

        if self.requested:
            self.discard()
            return
        if not transcript or live.inbox.active or live.inbox.reason:
            return
        try:
            task = spoken(transcript)
            if not task:
                return
            guide = _GUIDE.fullmatch(task)
            if guide:
                label = next(token for token in guide.groups() if token).strip()
                if not printable(label, 120):
                    return
                plan = None
            else:
                plan = parse(task, live.opts.region)
                if not plan or len(plan) != 1 or plan[0]["action"] != "click":
                    return
                label = plan[0]["target"]
            self.requested = True
            deadline = monotonic() + 1.5
            binding = _binding(live)
            if binding is None:
                return
            reply = live.desktop.invoke("skyuse_inspect", session=live.token, ocr=True,
                                        region=live.opts.region, match=label)
            if live.validate(reply["stream"]).get("foreground") is not True:
                return
            status, point = locate(reply, live.opts.region, label)
            if status != "found":
                return
            row = next(r for r in reply["targets"] if normalized(r.get("label") or "") == normalized(label))
            anchor = row.get("anchor")
            if plan and (not isinstance(anchor, str) or not re.fullmatch("[0-9a-f]{16}", anchor)):
                return
            if monotonic() > deadline or _binding(live) != binding:
                return
            self.transcript, self.task, self.plan = transcript, task, plan
            self.point, self.anchor = point, anchor
            self.binding, self.lease, self.expires = binding, live.lease, deadline
        except (Halt, OSError, RuntimeError, TypeError, ValueError, KeyError, AttributeError):
            self.discard()

    def final(self, transcript):
        if self.transcript != transcript:
            self.discard()
        self.transcript = None
        return self if self.requested else None

    def current(self, live, task):
        if (self.binding is None or self.lease is not live.lease
                or monotonic() > self.expires or self.task != task):
            return False
        return self.binding == _binding(live) and monotonic() <= self.expires

    def restrict(self, live, plan):
        # Use the normal engine path. The anchor only adds constraints to a
        # *fresh* OCR lookup, including the role and original bounding box.
        if not self.plan or self.plan != plan or not self.current(live, self.task):
            raise Halt("prepared_target_changed")
        return [dict(self.plan[0], anchor=self.anchor)]
