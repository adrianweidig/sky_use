"""Short, explicitly started input test. Only meter levels reach Studio."""
from __future__ import annotations

import json
import queue
from time import monotonic
import tkinter as tk

from .microphone import valid_device_key
from .studio_i18n import tr
from .studio_picker import center
from .studio_theme import BASE, BLUE, CARD, GREEN, LINE, MUTED, PINK, TEXT, WARN, Button

_MEASURED = ("signal", "quiet", "clipped")
_ERRORS = ("busy", "unavailable", "stopped")


def _unique(items):
    if len(items) != 1:
        raise ValueError("one field required")
    return dict(items)


class Levels:
    """Parse bounded, newline-delimited events. A partial reply never implies success."""

    def __init__(self):
        self.rest = ""
        self.count = 0
        self.result = None

    def feed(self, chunk):
        if not isinstance(chunk, str) or len(chunk) > 4096:
            raise ValueError("invalid level message")
        lines = (self.rest + chunk).split("\n")
        self.rest = lines.pop()
        if len(self.rest) > 96:
            raise ValueError("invalid level message")
        highest = None
        for line in lines:
            if len(line) > 96 or self.result is not None:
                raise ValueError("invalid level message")
            msg = json.loads(line, object_pairs_hook=_unique)
            if not isinstance(msg, dict):
                raise ValueError("invalid level message")
            level = msg.get("level")
            if type(level) is int and 0 <= level <= 100 and self.count < 80:
                self.count += 1
                highest = max(level, highest or 0)
            elif msg.get("result") in _MEASURED + _ERRORS:
                self.result = msg["result"]
            else:
                raise ValueError("invalid level message")
        return highest

    def finish(self, code):
        if not self.rest:
            if code == 0 and self.count and self.result in _MEASURED:
                return self.result
            if code == 1 and self.result in _ERRORS:
                return self.result
        return "unavailable"


def command(selected):
    args = ["voice", "--test-input", "--stdio"]
    if selected is not None:
        index, key = selected
        if type(index) is not int or not 0 <= index <= 999999 or not valid_device_key(key):
            raise ValueError("invalid microphone")
        args += ["--mic-device", str(index), "--mic-device-key", key]
    return args


def diagnosis(result):
    return {
        "signal": (GREEN, tr("Signal erkannt. Probiere jetzt einen Sprachbefehl aus.",
                             "Signal detected. Try a voice command next.")),
        "quiet": (WARN, tr("Zu leise. Prüfe das Mikrofon und die Eingangslautstärke.",
                           "Too quiet. Check the microphone and input volume.")),
        "clipped": (WARN, tr("Der Ton übersteuert. Senke die Eingangslautstärke.",
                             "Audio is clipping. Lower the input volume.")),
        "unavailable": (WARN, tr("Kein Zugriff. Prüfe die Mikrofonfreigabe und suche erneut nach Geräten.",
                                 "No access. Check microphone permissions and refresh the device list.")),
        "busy": (WARN, tr("Eine andere Sitzung verwendet das Mikrofon.", "Another session is using the microphone.")),
        "stopped": (MUTED, tr("Test beendet. Das Mikrofon ist wieder aus.", "Test stopped. The microphone is off.")),
    }[result]


class Meter:
    """Keep the original settings dialog and its unsaved values intact."""

    def __init__(self, owner, selected, name):
        self.owner = owner
        self.args = command(selected)
        self.job = self.timer = self.interrupted = None
        self.closed = self.closing = self.close_owner = self.shutdown = False
        t, d = owner.t, owner.d
        self.top = top = tk.Toplevel(owner, bg=BASE)
        top.withdraw()
        top.transient(owner)
        title = tr("Mikrofon testen", "Test microphone")
        top.title(title + " · SkyUse")
        top.protocol("WM_DELETE_WINDOW", self.close)
        top.bind("<Escape>", self.close)
        top.bind("<Unmap>", self._hidden)
        top.bind("<Destroy>", self._destroyed)

        outer = tk.Frame(top, bg=BASE, padx=d(18), pady=d(16))
        outer.pack(fill="both", expand=True)
        t.label(outer, title, 19, TEXT, True).pack(fill="x")
        t.label(outer, tr("Der Test misst fünf Sekunden lang nur den Pegel. Kein Ton wird gespeichert oder gesendet.",
                          "The test measures the input level for five seconds. No audio is saved or sent."),
                13, MUTED, wraplength=d(392)).pack(fill="x", pady=(d(5), d(14)))
        card = tk.Frame(outer, bg=CARD, padx=d(13), pady=d(12))
        card.pack(fill="x")
        t.label(card, name, 13, TEXT, True, wraplength=d(366)).pack(fill="x")
        self.bar = tk.Canvas(card, bg=CARD, width=d(365), height=d(16), bd=0, highlightthickness=0)
        self.bar.pack(fill="x", pady=d(9))
        self.ticks = []
        for i in range(28):
            x = i * 13
            self.ticks.append(self.bar.create_rectangle(d(x), 0, d(x+10), d(16), width=0, fill=LINE))
        self.status = t.label(card, tr("Bereit zum Testen. Das Mikrofon ist aus.", "Ready to test. The microphone is off."),
                              13, MUTED, wraplength=d(366), height=3, anchor="nw")
        self.status.pack(fill="x")
        row = tk.Frame(outer, bg=BASE)
        row.pack(fill="x", pady=(d(16), 0))
        Button(row, t, tr("Schließen", "Close"), self.close).pack(side="left")
        self.start = Button(row, t, tr("Test starten", "Start test"), self.begin, kind="primary", icon="mic")
        self.stop = Button(row, t, tr("Stopp", "Stop"), self.cancel, icon="stop")
        self.start.pack(side="right")
        top.update_idletasks()
        top.minsize(top.winfo_reqwidth(), top.winfo_reqheight())
        top.deiconify()
        center(top, owner)
        top.grab_set()
        self.start.focus_set()

    def draw(self, level):
        count = round(len(self.ticks) * level / 100)
        for i, item in enumerate(self.ticks):
            color = PINK if i >= 26 else WARN if i >= 23 else GREEN
            self.bar.itemconfigure(item, fill=color if i < count else LINE)

    def begin(self):
        if self.job or self.closed or self.closing or not self.owner._active() or not self.top.winfo_viewable():
            return
        self.interrupted = None
        self.levels = Levels()
        self.draw(0)
        try:
            self.job = self.owner.s.runner(self.args)
        except (OSError, ValueError, RuntimeError):
            self._finish("unavailable")
            return
        self.start.pack_forget()
        self.stop.set_enabled(True)
        self.stop.pack(side="right")
        self.stop.focus_set()
        self.status.configure(fg=BLUE, text=tr("Öffne Mikrofon …", "Opening microphone…"))
        self.deadline = monotonic() + 11
        self.timer = self.top.after(40, self.poll)

    def poll(self):
        self.timer = None
        if not self.job or self.closed:
            return
        if not self.owner._active() or not self.top.winfo_viewable():
            self.cancel()
        elif monotonic() >= self.deadline:
            self.cancel("unavailable")
        for _ in range(32):
            try:
                kind, chunk = self.job.events.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                self._finish(self.interrupted or self.levels.finish(chunk))
                return
            if kind == "out" and not self.interrupted:
                try:
                    level = self.levels.feed(chunk)
                except (ValueError, RecursionError):
                    self.cancel("unavailable")
                    continue
                if level is not None:
                    self.draw(level)
                    self.status.configure(fg=BLUE, text=tr("Sprich jetzt ein paar Wörter.", "Say a few words now."))
        self.timer = self.top.after(40, self.poll)

    def cancel(self, reason="stopped"):
        if self.job and not self.interrupted:
            self.interrupted = reason
            self.stop.set_enabled(False)
            self.status.configure(fg=MUTED, text=tr("Test wird beendet …", "Stopping test…"))
            self.job.stop()

    def _finish(self, result):
        self.job = None
        if self.closing:
            self.close()
            return
        self.draw(0)
        color, text = diagnosis(result)
        self.status.configure(fg=color, text=text)
        self.stop.pack_forget()
        self.start.pack(side="right")
        self.start.focus_set()

    def _hidden(self, event):
        if event.widget is self.top:
            self.cancel()

    def _destroyed(self, event):
        if event.widget is self.top and not self.closed:
            self.closed = True
            if self.job:
                self.job.stop()
            self.owner.meter = None

    def close(self, *_, close_owner=False, shutdown=False):
        if self.closed:
            return "break"
        self.closing = True
        self.close_owner |= close_owner
        self.shutdown |= shutdown
        if self.job:
            self.cancel()
            return "break"
        self.closed = True
        self.owner.meter = None
        self.top.destroy()
        if self.close_owner:
            self.owner.close(shutdown=self.shutdown)
        elif not self.owner.closed and self.owner.winfo_viewable():
            self.owner.grab_set()
            self.owner.test_input.focus_set()
        return "break"
