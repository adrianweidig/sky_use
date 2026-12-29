"""Bounded undo for one unsent Studio draft shared by its two entry widgets."""
from collections import deque
from dataclasses import dataclass, field
import sys
import time

_MAX = 1024  # Match studio_live.request_text.


@dataclass(frozen=True)
class Draft:
    value: str = field(repr=False)
    cursor: int
    selection: tuple[int, int] | None = None

    @classmethod
    def read(cls, entry):
        value = entry.get()
        if len(value) > _MAX:
            return None
        selected = ((entry.index("sel.first"), entry.index("sel.last"))
                    if entry.selection_present() else None)
        return cls(value, entry.index("insert"), selected)


def edit_kind(before, after):
    """Only join adjacent single edits. Tk owns cursor offsets for complex text."""
    a, b = before.value, after.value
    i, j = before.cursor, after.cursor
    if before.selection or after.selection or not 0 <= i <= len(a) or not 0 <= j <= len(b):
        return "replace"
    if j == i + 1 and len(b) == len(a) + 1 and a == b[:i] + b[j:]:
        return "boundary" if b[i].isspace() else "typing"
    if len(b) == len(a) - 1:
        if j == i - 1 and b == a[:j] + a[i:]:
            return "backspace"
        if j == i and b == a[:i] + a[i+1:]:
            return "delete"
    return "replace"


class Composer:
    """No global bindings, polling, command submission, clipboard access or disk state."""
    def __init__(self, variable, *, clock=time.monotonic):
        self.variable, self.clock = variable, clock
        self._previous, self._next = deque(maxlen=64), deque(maxlen=64)
        self._applying = False
        self.clear()
        # A submitted or programmatically replaced draft starts a new history.
        variable.trace_add("write", self._changed)

    def clear(self):
        self._previous.clear()
        self._next.clear()
        self._group = self._pending = None

    def _changed(self, *_):
        if self._pending is None and not self._applying:
            self.clear()

    def _remember(self, before, after):
        if before is None or after is None:
            self.clear()
            return
        if before.value == after.value:
            if before != after:
                self._group = None
            return
        gesture = edit_kind(before, after)
        now = self.clock()
        prior = self._group
        if not (prior and gesture in ("typing","backspace","delete") and prior[0] == gesture
                and prior[1] == before and 0 <= now-prior[2] <= .75):
            self._previous.append(before)
        self._next.clear()
        self._group = gesture, after, now

    def _finish(self, ticket=None):
        if self._pending is None or (ticket is not None and ticket is not self._pending[2]):
            return
        entry, before, _ = self._pending
        self._pending = None
        if not entry.winfo_exists():
            self.clear()
            return
        self._remember(before, Draft.read(entry))

    def _before(self, entry):
        self._finish()
        if str(entry.cget("state")) != "normal":
            return
        ticket = object()
        self._pending = entry, Draft.read(entry), ticket
        # A deferred UI callback must not retain an already submitted draft.
        entry.after_idle(lambda: self._finish(ticket))

    def restore(self, entry, *, redo=False):
        self._finish()
        source, target = ((self._next, self._previous) if redo else (self._previous, self._next))
        if not source or str(entry.cget("state")) != "normal":
            return "break"
        current = Draft.read(entry)
        if current is None or current.value != self.variable.get():
            self.clear()
            return "break"
        snapshot = source.pop()
        self._group = None
        self._applying = True
        try:
            self.variable.set(snapshot.value)
            if entry.get() != snapshot.value:
                self.clear()
                return "break"
            entry.selection_clear()
            if snapshot.selection:
                start, end = snapshot.selection
                anchor = end if snapshot.cursor == start else start
                entry.selection_from(anchor)
                entry.selection_to(start if anchor == end else end)
            entry.icursor(snapshot.cursor)
            target.append(current)
        finally:
            self._applying = False
        return "break"

    def attach(self, entry):
        def boundary(_):
            self._finish()
            self._group = None
        def detached(_):
            if self._pending and self._pending[0] is entry:
                self.clear()
        for event in ("<KeyPress>", "<<Paste>>", "<<Cut>>", "<<Clear>>", "<<PasteSelection>>"):
            entry.bind(event, lambda _: self._before(entry), add="+")
        for event in ("<FocusOut>", "<Button-1>"):
            entry.bind(event, boundary, add="+")
        entry.bind("<Destroy>", detached, add="+")
        for event in ("<<Undo>>", "<Control-z>"):
            entry.bind(event, lambda _: self.restore(entry))
        for event in ("<<Redo>>", "<Control-y>", "<Control-Shift-Z>"):
            entry.bind(event, lambda _: self.restore(entry, redo=True))
        if sys.platform == "darwin":
            entry.bind("<Command-z>", lambda _: self.restore(entry))
            entry.bind("<Command-Shift-Z>", lambda _: self.restore(entry, redo=True))
