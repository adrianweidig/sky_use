"""Visible, cancellable enrollment. No audio or recognized text crosses the pipe."""
from __future__ import annotations

import json
import queue
from time import monotonic
import tkinter as tk
from tkinter import messagebox

from . import wake_store
from .studio_i18n import tr
from .studio_meter import command, diagnosis
from .studio_picker import center
from .studio_theme import BASE, BLUE, CARD, GREEN, LINE, MUTED, PINK, TEXT, WARN, Button
from .wake_pattern import QUICK_REPETITIONS, REPETITIONS


def _result(value):
    messages = {
        "learned": (GREEN, tr("Eingelernt. Teste das Wort und dann einen ähnlich klingenden Namen.",
                              "Learned. Try your phrase, then test a similar sounding name.")),
        "matched": (GREEN, tr("Erkannt. Der Test löst keinen Auftrag aus.", "Recognized. This test runs no command.")),
        "missed": (WARN, tr("Kein Treffer. Sprich nur das Wort oder lerne es neu ein.",
                           "No match. Say just the phrase or teach it again.")),
        "incomplete": (WARN, tr("Zeit abgelaufen. Wiederhole das Wort mit kurzen Pausen.",
                               "Time is up. Repeat the phrase with short pauses.")),
        "storage": (WARN, tr("Klangmuster nicht verfügbar. Prüfe den Zugriff auf den SkyUse-Ordner.",
                            "Sound pattern unavailable. Check access to the SkyUse folder.")),
        "inconsistent": (WARN, tr("Kein verlässliches Klangmuster gefunden. Das bisherige Profil bleibt erhalten. Du kannst das Wort auch ohne Schnellstart verwenden.",
                                 "No reliable pattern found. Your previous profile is unchanged. You can also use the phrase without Quick wake.")),
    }
    return messages[value] if value in messages else diagnosis(value)


class Pattern:
    def __init__(self, profile):
        self.profile, self.s, self.word = profile, profile.s, profile.saved.word
        live = self.s.live
        self.args = command(None if live.device is None else (live.device, live.device_key))
        self.negative = False
        self.job = self.timer = None
        self.closed = self.closing = self.shutdown = self.cancelled = False
        t, d = self.s.t, self.s.d
        self.top = top = tk.Toplevel(self.s.root, bg=BASE)
        top.withdraw()
        top.transient(self.s.root)
        title = tr("Schnellstart", "Quick wake")
        top.title(title + " – SkyUse")
        top.protocol("WM_DELETE_WINDOW", self.close)
        top.bind("<Escape>", self.close)
        top.bind("<Unmap>", self._hidden)
        top.bind("<Destroy>", self._destroyed)
        body = tk.Frame(top, bg=BASE, padx=d(22), pady=d(19))
        body.pack(fill="both", expand=True)
        t.label(body, title, 21, TEXT, True).pack(fill="x")
        intro = tr("Für die lokale Wortprüfung brauchst du kein Klangmuster. Optional kannst du mit „Einlernen“ fünf Beispiele aufnehmen.",
                   "Local phrase detection works without a sound pattern. To add one, select Start training and say the phrase five times.")
        t.label(body, intro, 14, MUTED, wraplength=d(484)).pack(fill="x", pady=(d(6),d(14)))
        panel = tk.Frame(body, bg=CARD, padx=d(16), pady=d(14), highlightthickness=1, highlightbackground=LINE)
        panel.pack(fill="x")
        header = tk.Frame(panel, bg=CARD)
        header.pack(fill="x")
        self.count = t.label(header, "", 14, BLUE, True)
        self.count.pack(side="right", padx=(d(8),0))
        t.label(header, self.word, 18, TEXT, True, wraplength=d(342)).pack(side="left")
        bars = tk.Frame(panel, bg=CARD)
        bars.pack(fill="x", pady=d(12))
        self.steps = []
        for i in range(REPETITIONS):
            block = tk.Frame(bars, bg=LINE, height=d(6), width=d(40))
            block.pack(side="left", fill="x", expand=True, padx=(d(4) if i else 0,0))
            self.steps.append(block)
        self.status = t.label(panel, "", 13, BLUE, wraplength=d(446), height=3, anchor="nw")
        self.status.pack(fill="x")
        self._progress(0)
        note = tr("Bis zu 90 Sekunden. Erst nach der Prüfung ersetzt SkyUse das bisherige Muster. Nur Klangmerkmale bleiben lokal gespeichert.",
                  "Up to 90 seconds. SkyUse replaces your pattern after validation. Only sound features are saved locally.")
        from .wake_audio import hybrid_enabled
        t.label(body, note, 12, MUTED, wraplength=d(484)).pack(fill="x", pady=(d(12),d(6)))
        self.hybrid = tk.BooleanVar(top, value=hybrid_enabled(self.word))
        self.verify = t.check(body, tr("Aktivierungswort zusätzlich lokal prüfen",
                                       "Also verify this wake phrase locally"), self.hybrid)
        self.verify.pack(fill="x")
        self.hybrid.trace_add("write", self._verification)
        t.label(body, tr("Prüft Sprache und verfügbare Schlüsselwortmodelle getrennt. "
                         "Ein Klangtreffer allein öffnet nur einen neuen Sprachdurchgang.",
                         "Checks speech and available keyword models independently. "
                         "An acoustic match alone can only start a new turn."),
                12, MUTED, wraplength=d(484)).pack(fill="x", pady=(0,d(6)))
        options = tk.Frame(body, bg=BASE)
        options.pack(fill="x")
        self.enabled = tk.BooleanVar(top)
        self.use = t.check(options, tr("In dieser Sitzung verwenden", "Use in this Studio session"), self.enabled)
        self.enabled.trace_add("write", self._toggle)
        self.remove = Button(options, t, tr("Muster löschen", "Delete pattern"), self.forget, kind="link", height=30)
        footer = tk.Frame(body, bg=BASE)
        footer.pack(fill="x", pady=(d(14),0))
        Button(footer, t, tr("Schließen", "Close"), self.close).pack(side="left")
        self.begin = Button(footer, t, tr("Einlernen", "Start training"), lambda: self.start(True),
                            kind="primary", icon="mic")
        self.counter = Button(footer, t, tr("Gegenprobe", "Negative test"), lambda: self.start(False, negative=True))
        self.test = Button(footer, t, tr("Wort testen", "Test phrase"), lambda: self.start(False), kind="primary")
        self.stop = Button(footer, t, tr("Stopp", "Stop"), self.cancel, icon="stop", kind="danger")
        self.refresh()
        if self.profile.enrolled:
            self._saved_progress()
        device = (live.device_name if live.device is not None else tr("Standardmikrofon", "Default microphone"))
        self.status.configure(text=tr("Mikrofon aus    {}", "Microphone off    {}").format(device))
        top.deiconify()
        center(top, self.s.root)
        top.minsize(top.winfo_reqwidth(), top.winfo_reqheight())
        top.grab_set()
        (self.test if profile.enrolled or self.hybrid.get() else self.begin).focus_set()

    def _verification(self, *_):
        from .wake_audio import set_hybrid, hybrid_enabled
        try:
            set_hybrid(self.word, self.hybrid.get())
        except (ValueError, OSError, TypeError, RuntimeError):
            self.hybrid.set(hybrid_enabled(self.word))
            self.status.configure(text=_result("storage")[1], fg=WARN)
            return
        self.status.configure(text=tr("Prüfung für dieses Wort gespeichert. Mikrofon aus.",
                                      "Verification setting saved for this phrase. Microphone off."), fg=GREEN)
        self.refresh()

    def _toggle(self, *_):
        if self.profile.enrolled or self.hybrid.get():
            self.profile.skip_pattern = not self.enabled.get()
            self.profile.changed()

    def refresh(self):
        self.verify.set_enabled(True)
        self.stop.pack_forget()
        self.use.pack_forget()
        self.remove.pack_forget()
        self.test.pack_forget()
        self.counter.pack_forget()
        self.profile.enrolled = wake_store.has(self.word)
        self.begin.pack_forget()
        available = self.profile.enrolled or self.hybrid.get()
        self.begin.kind = "" if available else "primary"
        self.begin.draw()
        if available:
            self.enabled.set(not self.profile.skip_pattern)
            self.use.set_enabled(True)
            self.use.pack(side="left")
            self.test.pack(side="right")
            self.counter.pack(side="right")
        self.begin.pack(side="right", padx=self.s.d(8) if available else 0)
        if self.profile.enrolled or wake_store.exists():
            self.remove.set_enabled(True)
            self.remove.pack(side="right")
        self.profile.changed()

    def _saved_progress(self):
        try:
            samples = wake_store.load(self.word)
        except ValueError:
            samples = None
        self._progress(len(samples) if samples else 0)

    def _progress(self, n, *, more=False):
        total = REPETITIONS if more or n > QUICK_REPETITIONS else QUICK_REPETITIONS
        self.count.configure(text=f"{n} / {total}")
        for i, block in enumerate(self.steps):
            step = i * total // REPETITIONS
            block.configure(bg=GREEN if step < n else PINK if step == n and self.job else LINE)

    def forget(self):
        if self.job or self.closed or not messagebox.askyesno(
                tr("Muster löschen?", "Delete pattern?"),
                tr("SkyUse verwendet danach die normale Spracherkennung. Wort und Stimme bleiben gespeichert.",
                   "SkyUse will return to standard speech recognition. Your phrase and voice stay saved."),
                parent=self.top, default="no"):
            return
        try:
            wake_store.forget()
        except ValueError:
            self.status.configure(text=_result("storage")[1], fg=WARN)
            return
        self.profile.skip_pattern = False
        self._progress(0)
        self.refresh()
        self.status.configure(text=tr("Muster gelöscht.", "Pattern deleted."), fg=GREEN)

    def start(self, learn, *, negative=False):
        if (self.job or self.closed or self.closing or self.s.job or not self.top.winfo_viewable()
                or not self.profile.visible() or self.profile.saved.word != self.word):
            return
        self.negative = negative
        self.learn = learn
        args = ["voice", "--learn-wake" if learn else "--check-pattern", *self.args[2:]]
        self.counted, self.rest, self.result = -1, "", None
        self.more = False
        self.cancelled = False
        try:
            self.job = self.s.runner(args, test_word=self.word)
        except (ValueError, RuntimeError, OSError):
            self.finish("unavailable")
            return
        self.begin.pack_forget()
        self.test.pack_forget()
        self.counter.pack_forget()
        self.remove.set_enabled(False)
        self.use.set_enabled(False)
        self.verify.set_enabled(False)
        self.stop.pack(side="right")
        self.stop.set_enabled(True)
        self.stop.focus_set()
        self._progress(0)
        self.status.configure(text=tr("Öffne Mikrofon …", "Opening microphone…"), fg=BLUE)
        self.deadline = monotonic() + (98 if learn else 16)
        self.timer = self.top.after(40, self.poll)

    def _read(self, data):
        if len(data) > 4096:
            raise ValueError
        lines = (self.rest + data).split("\n")
        self.rest = lines.pop()
        if len(self.rest) > 128:
            raise ValueError
        for line in lines:
            msg = json.loads(line)
            if type(msg) is not dict or len(msg) != 1 or self.result:
                raise ValueError
            key, n = next(iter(msg.items()))
            if key == "result" and type(n) is str and n in {
                "learned", "matched", "missed", "stopped", "unavailable", "storage", "busy", "quiet",
                "inconsistent", "incomplete", "failed"
            }:
                self.result = n
            elif type(n) is not int or not 0 <= n <= (REPETITIONS if self.learn else 0):
                raise ValueError
            elif key == "count" and n == self.counted + 1:
                self._progress(n)
                self.counted = n
                text = (tr("Sag jetzt nur „{}“.", "Say only “{}” now.").format(self.word)
                        if n not in (QUICK_REPETITIONS, REPETITIONS)
                        else tr("Prüfe die Beispiele …", "Checking the examples…"))
                if self.negative:
                    text = tr("Sag jetzt einen anderen, ähnlich klingenden Namen.", "Say a different, similar sounding name.")
                self.status.configure(fg=GREEN, text=text)
            elif self.learn and key == "more" and n == self.counted == QUICK_REPETITIONS and not self.more:
                self.more = True
                self._progress(n, more=True)
                self.status.configure(fg=BLUE, text=tr("Bitte noch fünfmal mit kurzen Pausen.",
                                                       "Five more times, with short pauses."))
            elif self.learn and key == "retry" and n == self.counted:
                self.status.configure(fg=WARN, text=tr("Bitte wiederhole das Wort in normaler Lautstärke.",
                                                       "Please repeat the phrase at a normal volume."))
            else:
                raise ValueError

    def poll(self):
        self.timer = None
        if self.closed or not self.job:
            return
        if (not self.top.winfo_viewable() or not self.profile.visible() or self.s.job
                or self.s.closing or monotonic() >= self.deadline):
            self.cancel()
        for _ in range(32):
            try:
                kind, chunk = self.job.events.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                outcome = "unavailable"
                if self.cancelled:
                    outcome = "stopped"
                elif not self.rest:
                    if chunk == 0:
                        if self.learn and self.counted in (QUICK_REPETITIONS, REPETITIONS) and self.result == "learned":
                            outcome = "learned" if wake_store.has(self.word) else "storage"
                        elif not self.learn and self.counted == 0 and self.result in ("matched","missed","quiet"):
                            outcome = self.result
                    elif self.result in ("inconsistent", "incomplete", "stopped", "storage", "busy"):
                        outcome = self.result
                self.finish(outcome)
                return
            if kind == "out" and not self.cancelled:
                try:
                    self._read(chunk)
                except (ValueError, RecursionError, TypeError):
                    self.cancel()
        self.timer = self.top.after(40, self.poll)

    def cancel(self):
        if self.job and not self.cancelled:
            self.cancelled = True
            self.stop.set_enabled(False)
            self.status.configure(fg=MUTED, text=tr("Test wird beendet …", "Stopping test…"))
            self.job.stop()

    def finish(self, result):
        self.job = None
        if result == "learned":
            self.profile.skip_pattern = False
        if self.closing:
            self.close()
            return
        self.refresh()
        if result == "matched":
            self._saved_progress()
        else:
            self._progress(self.counted if result == "learned" else 0)
        color, text = _result(result)
        if self.negative and result in ("matched", "missed"):
            if result == "matched":
                color, text = WARN, tr("Fehlaktivierung. Lerne das Wort neu ein und wiederhole beide Tests.",
                                       "False wake. Retrain the phrase and repeat both tests.")
            else:
                color, text = GREEN, tr("Gegenprobe bestanden. Der andere Name wurde abgelehnt.",
                                        "Negative test passed. The other name was rejected.")
        self.status.configure(text=text, fg=color)
        (self.test if self.profile.enrolled or self.hybrid.get() else self.begin).focus_set()
        center(self.top, self.s.root)

    def _hidden(self, event):
        if event.widget is self.top:
            self.cancel()

    def _destroyed(self, event):
        if event.widget is self.top:
            if self.timer:
                self.s.root.after_cancel(self.timer)
            if self.job and not self.cancelled:
                self.job.stop()
            self.closed = True
            self.profile.listener.pattern = None

    def close(self, *_, shutdown=False):
        if not self.closed:
            self.closing = True
            self.shutdown |= shutdown
            if self.job:
                self.cancel()
            else:
                self.top.destroy()
                if self.shutdown:
                    self.s.close()
        return "break"
