"""Separate local level and wake checks, with an optional single spelling preview."""
from __future__ import annotations

import json
import queue
from time import monotonic
import tkinter as tk

from .microphone import valid_device_key
from .live_voice import LANGS, valid_alternate, valid_word
from .studio_commands import BUNDLED_STT
from .studio_i18n import tr
from .studio_picker import center
from .studio_theme import BASE, BLUE, CARD, GREEN, LINE, MUTED, PINK, TEXT, WARN, Button

_MEASURED = ("signal", "quiet", "clipped")
_ERRORS = ("busy", "unavailable", "stopped")
_WORD_RESULTS = ("matched", "missed")
_WORD_ERRORS = ("model", "failed")


def _unique(items):
    if len(items) != 1:
        raise ValueError("one field required")
    return dict(items)


class Levels:
    """Parse bounded, newline-delimited events. A partial reply never implies success."""

    def __init__(self, *, wake=False, suggest_for=""):
        self.wake = wake
        self.suggest_for = suggest_for if wake and valid_word(suggest_for) else ""
        self.limit = 600 if self.suggest_for else 96
        self.variant = ""
        self.recognizing = False
        self.rest = ""
        self.count = 0
        self.result = None

    def feed(self, chunk):
        if not isinstance(chunk, str) or len(chunk) > 4096:
            raise ValueError("invalid level message")
        lines = (self.rest + chunk).split("\n")
        self.rest = lines.pop()
        if len(self.rest) > self.limit:
            raise ValueError("invalid level message")
        highest = None
        for line in lines:
            if len(line) > self.limit or self.result is not None:
                raise ValueError("invalid level message")
            msg = json.loads(line, object_pairs_hook=_unique)
            if not isinstance(msg, dict):
                raise ValueError("invalid level message")
            level = msg.get("level")
            if not self.recognizing and type(level) is int and 0 <= level <= 100 and self.count < 80:
                self.count += 1
                highest = max(level, highest or 0)
            elif self.wake and self.count and not self.recognizing and msg.get("stage") == "recognizing":
                self.recognizing = True
            elif (self.suggest_for and self.recognizing and not self.variant and msg.get("variant")
                  and valid_alternate(self.suggest_for, msg["variant"])):
                self.variant = msg["variant"]
            elif msg.get("result") in _ERRORS:
                self.result = msg["result"]
            elif self.wake and msg.get("result") in _WORD_ERRORS:
                self.result = msg["result"]
            elif msg.get("result") in self._results():
                self.result = msg["result"]
            else:
                raise ValueError("invalid level message")
        return highest

    def _results(self):
        if self.wake:
            return _WORD_RESULTS if self.recognizing else ("quiet", "clipped", "missed")
        return _MEASURED

    def finish(self, code):
        if not self.rest:
            if code == 0 and self.count and self.result in self._results():
                return self.result
            if code == 1 and self.result in _ERRORS + (_WORD_ERRORS if self.wake else ()):
                return self.result
        return "failed" if self.wake else "unavailable"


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
        "matched": (GREEN, tr("Aktivierungswort erkannt. Die Probe ist beendet.",
                              "Wake phrase recognized. The test is complete.")),
        "missed": (WARN, tr("Aktivierungswort nicht erkannt. Sprich nur die angezeigten Wörter.",
                            "Wake phrase not recognized. Say only the words shown.")),
        "model": (WARN, tr("Wähle unter Verbindung eine installierte lokale Spracherkennung.",
                           "Choose an installed local speech recognizer in Connection.")),
        "failed": (WARN, tr("Probe fehlgeschlagen. Prüfe zuerst den Pegel, dann das Sprachmodell unter Verbindung.",
                            "Test failed. Check Input level first, then the speech model in Connection.")),
        "invalid": (WARN, tr("Schließe den Test und wähle ein gültiges Aktivierungswort.",
                             "Close the test and choose a valid wake phrase.")),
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
        self.wake = False
        self.word = ""
        self.candidate = ""
        self.offer = tk.BooleanVar(owner, False)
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
        switches = tk.Frame(outer, bg=CARD)
        switches.pack(fill="x", pady=(d(12), d(8)))
        self.modes = []
        for wake, label in ((False, tr("Pegel", "Input level")), (True, tr("Aktivierungswort", "Wake phrase"))):
            button = Button(switches, t, label, lambda mode=wake: self.choose(mode),
                            height=33, active=not wake, kind="segment")
            button.pack(side="left", expand=True, fill="x")
            self.modes.append(button)
        self.note = t.label(outer, "", 13, MUTED, wraplength=d(392), anchor="w", height=3)
        self.note.pack(fill="x", pady=(0, d(12)))
        card = tk.Frame(outer, bg=CARD, padx=d(13), pady=d(12))
        card.pack(fill="x")
        t.label(card, name, 13, TEXT, True, wraplength=d(366)).pack(fill="x")
        self.bar = tk.Canvas(card, bg=CARD, width=d(365), height=d(16), bd=0, highlightthickness=0)
        self.bar.pack(fill="x", pady=d(9))
        self.ticks = []
        for i in range(28):
            x = i * 13
            self.ticks.append(self.bar.create_rectangle(d(x), 0, d(x+10), d(16), width=0, fill=LINE))
        self.status = t.label(card, "", 13, MUTED, wraplength=d(366), height=3, anchor="nw")
        self.status.pack(fill="x")
        self.extra = tk.Frame(outer, bg=BASE)
        self.option = t.check(self.extra, "", self.offer)
        self.choice = t.label(self.extra, "", 13, MUTED, wraplength=d(346), cursor="hand2")
        self.option_button = Button(self.extra, t, tr("Übernehmen", "Apply"), self.accept, kind="link")
        self.remove_button = Button(self.extra, t, tr("Entfernen", "Remove"), self.remove, kind="link")
        row = self.footer = tk.Frame(outer, bg=BASE)
        row.pack(fill="x", pady=(d(16), 0))
        Button(row, t, tr("Schließen", "Close"), self.close).pack(side="left")
        self.start = Button(row, t, tr("Test starten", "Start test"), self.begin, kind="primary", icon="mic")
        self.stop = Button(row, t, tr("Stopp", "Stop"), self.cancel, icon="stop")
        self.start.pack(side="right")
        self.choose(False)
        top.update_idletasks()
        top.minsize(top.winfo_reqwidth(), top.winfo_reqheight())
        top.deiconify()
        center(top, owner)
        top.grab_set()
        self.start.focus_set()

    def choose(self, wake):
        if self.job or self.closing or self.closed:
            return
        self.wake = wake
        self.word = self.owner.word.get().strip() if wake else ""
        self.candidate = ""
        self.offer.set(False)
        for i, button in enumerate(self.modes):
            button.active = bool(i) == wake
            button.draw()
        self.draw(0)
        self.note.configure(text=(
            tr("SkyUse prüft fünf Sekunden Ton lokal. Keine Speicherung, keine Übertragung und keine Befehle.",
               "SkyUse checks five seconds of audio locally. No saving, sharing or commands.")
            if wake else
            tr("Der Test misst fünf Sekunden lang nur den Pegel. Kein Ton wird gespeichert oder gesendet.",
               "The test measures the input level for five seconds. No audio is saved or sent.")))
        error = self.problem()
        self.start.set_enabled(not error)
        if error:
            color, text = diagnosis(error)
        elif wake:
            color, text = MUTED, tr("Sag nach dem Start nur „{}“. Das Mikrofon ist aus.",
                                    "After starting, say only “{}”. The microphone is off.").format(self.word)
        else:
            color, text = MUTED, tr("Bereit zum Testen. Das Mikrofon ist aus.", "Ready to test. The microphone is off.")
        self.status.configure(fg=color, text=text)
        self.show_option()

    def show_option(self):
        area = self.extra
        for widget in area.winfo_children():
            widget.pack_forget()
        if not self.wake or self.problem() or len(self.word) < 5 or not self.word.isalpha():
            area.pack_forget()
            return
        area.pack(fill="x", before=self.footer, pady=(self.owner.d(12), 0))
        name = self.owner.alternate.get()
        if name or self.candidate:
            action = self.remove_button if name else self.option_button
            action.pack(side="right")
            action.set_enabled(not self.job)
            label = (tr("Auch „{}“ allein aktiviert SkyUse.", "“{}” alone also wakes SkyUse.").format(name)
                     if name else tr("„{}“ auch als einzelnen Weckruf zulassen?",
                                     "Also allow “{}” as a standalone wake phrase?").format(self.candidate))
            self.choice.configure(text=label, cursor="", fg=BLUE, wraplength=self.owner.d(254))
            self.choice.unbind("<Button-1>")
        else:
            self.option.pack(side="left")
            self.option.set_enabled(not self.job)
            self.choice.configure(text=tr("Bei genau einem abweichenden Buchstaben die Schreibweise anzeigen.",
                                          "Show the spelling if a single letter differs."),
                                  cursor="hand2", fg=MUTED, wraplength=self.owner.d(346))
            self.choice.bind("<Button-1>", lambda _: self.option.invoke())
        self.choice.pack(side="left", fill="x", expand=True)

    def accept(self):
        if (self.job or self.closed or self.closing or self.problem() or not self.candidate
                or not self.offer.get() or not valid_alternate(self.word, self.candidate)):
            return
        self.owner.alternate.set(self.candidate)
        self.changed()

    def remove(self):
        if not self.job and not self.closed and not self.closing:
            self.owner.alternate.set("")
            self.changed()

    def changed(self):
        self.candidate = ""
        self.offer.set(False)
        self.show_option()
        self.status.configure(fg=BLUE, text=tr("Schließe den Test und speichere die Stimmeinstellungen.",
                                               "Close the test and save your voice settings."))
        self.start.focus_set()

    def problem(self):
        if self.wake:
            if (not valid_word(self.word) or self.word != self.owner.word.get().strip()
                    or not valid_alternate(self.word, self.owner.alternate.get())):
                return "invalid"
            if self.owner.s.stt.get() not in BUNDLED_STT or self.owner.hear.get() not in ("auto", *LANGS):
                return "model"
        return None

    def draw(self, level):
        count = round(len(self.ticks) * level / 100)
        for i, item in enumerate(self.ticks):
            color = PINK if i >= 26 else WARN if i >= 23 else GREEN
            self.bar.itemconfigure(item, fill=color if i < count else LINE)

    def begin(self):
        if self.job or self.closed or self.closing or not self.owner._active() or not self.top.winfo_viewable():
            return
        error = self.problem()
        if error:
            self._finish(error)
            return
        self.interrupted = None
        alternate = self.owner.alternate.get() if self.wake else ""
        suggest = self.wake and not alternate and self.offer.get() and self.word.isalpha() and len(self.word) >= 5
        self.levels = Levels(wake=self.wake, suggest_for=self.word if suggest else "")
        self.candidate = ""
        self.draw(0)
        try:
            if self.wake:
                args = ["voice", "--test-wake", *self.args[2:], "--stt", self.owner.s.stt.get(),
                        "--speech-language", self.owner.hear.get()]
                if suggest:
                    args.append("--suggest-spelling")
                self.job = self.owner.s.runner(args, test_word=self.word, test_alternate=alternate)
            else:
                self.job = self.owner.s.runner(self.args)
        except (OSError, ValueError, RuntimeError):
            self._finish("unavailable")
            return
        self.start.pack_forget()
        self.show_option()
        for button in self.modes:
            button.set_enabled(False)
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
            self.cancel("failed" if self.wake and self.levels.recognizing else "unavailable")
        for _ in range(32):
            try:
                kind, chunk = self.job.events.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                self._finish(self.interrupted or self.levels.finish(chunk))
                return
            if kind == "out" and not self.interrupted:
                hearing = self.levels.recognizing
                try:
                    level = self.levels.feed(chunk)
                except (ValueError, RecursionError):
                    self.cancel("unavailable")
                    continue
                if self.levels.recognizing and not hearing:
                    self.deadline = monotonic() + 33
                    self.draw(0)
                    self.status.configure(fg=BLUE, text=tr("Mikrofon aus. SkyUse prüft das Aktivierungswort lokal …",
                                                           "Microphone off. Checking the wake phrase locally…"))
                elif level is not None:
                    self.draw(level)
                    self.status.configure(fg=BLUE, text=(
                        tr("Sag jetzt nur „{}“.", "Say only “{}” now.").format(self.word) if self.wake else
                        tr("Sprich jetzt ein paar Wörter.", "Say a few words now.")))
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
        if result == "missed" and not self.levels.variant:
            text = tr("Sprich beim nächsten Versuch nur „{}“.", "Try saying “{}” again on its own.").format(self.word)
        self.status.configure(fg=color, text=text)
        self.stop.pack_forget()
        self.candidate = self.levels.variant if result == "missed" else ""
        self.show_option()
        for button in self.modes:
            button.set_enabled(True)
        self.start.set_enabled(not self.problem())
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
