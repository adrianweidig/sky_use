"""Editable listening preferences. Microphone and input grants are never saved here."""
from __future__ import annotations

from dataclasses import replace
import tkinter as tk
from tkinter import ttk

from . import live_voice, wake_store
from .studio_i18n import language, tr
from .studio_input_menu import InputMenu
from .studio_theme import CARD, FIELD, GREEN, LINE, MUTED, PINK, TEXT, WARN, Button


class Profile:
    """Keep edits through redraws. Only explicit saves replace the user's preferences."""

    def __init__(self, listener):
        self.listener = listener
        self.s = s = listener.s
        self.word = tk.StringVar(s.root)
        self.answer = tk.StringVar(s.root)
        self.mode = s.live.voice.mode
        self.saved = None
        self.skip_pattern = False
        self.menu = self.frame = None
        self.sync(s.live.voice)
        self.expanded = not self.enrolled
        for value in (self.word, self.answer):
            value.trace_add("write", self.changed)

    def sync(self, voice):
        self.saved, self.mode = voice, voice.mode
        self.enrolled = wake_store.has(voice.word)
        self.word.set(voice.word)
        self.answer.set(voice.answer)
        if self.visible():
            self.output.current(self.options.index(self.mode))
            self.changed()

    def visible(self):
        return self.frame is not None and self.frame.winfo_exists() and self.s.page == "listen"

    def close(self):
        if self.menu is not None:
            self.menu.close()
            self.menu = None
        self.frame = None

    def _entry(self, parent, label, var, column):
        t, d = self.s.t, self.s.d
        box = self._box(parent, label, column)
        edge = tk.Frame(box, bg=FIELD, highlightbackground=LINE, highlightthickness=1,
                        highlightcolor=PINK, height=d(34))
        edge.place(y=d(23), relwidth=1)
        edge.pack_propagate(False)
        entry = t.entry(edge, var, exportselection=False, width=1, disabledbackground=FIELD,
                        disabledforeground=MUTED)
        entry.configure(highlightthickness=0)
        entry.pack(fill="both", expand=True, padx=d(10))
        entry.bind("<FocusIn>", lambda _: edge.configure(highlightbackground=PINK))
        entry.bind("<FocusOut>", lambda _: (edge.configure(highlightbackground=LINE), self.changed()))
        entry.bind("<Command-s>" if self.s.platform == "darwin" else "<Control-s>", self.save)
        for part in (edge, box.winfo_children()[0]):
            part.bind("<Button-1>", lambda _, e=entry: e.focus_set())
        return entry

    def _box(self, parent, label, column):
        d, t = self.s.d, self.s.t
        cell = tk.Frame(parent, bg=CARD)
        cell.place(relx=column*.5, relwidth=.5, x=d(10) if column else 0, width=-d(10),
                   y=0, relheight=1)
        t.label(cell, label, 13, MUTED, True, width=1).place(relwidth=1, height=d(18))
        return cell

    def render(self):
        self.close()
        s, t, d = self.s, self.s.t, self.s.d
        frame = self.frame = s.card(219, pad=18)
        row = s.row(frame, 34, 12)
        self.advanced = Button(row, t, tr("Stimme und Sprache", "Voice and language"),
                               self.configure, icon="settings", height=34)
        self.advanced.pack(side="right")
        self.learn = Button(row, t, tr("Wort lernen", "Teach phrase"), self.teach, height=34, icon="mic")
        self.learn.pack(side="right", padx=(d(6), d(8)))
        self.save_button = Button(row, t, tr("Speichern", "Save"), self.save, icon="check",
                                  kind="primary", height=34)
        self.toggle = Button(row, t, "", self.fold, kind="link", height=34)
        self.toggle.pack(side="left")
        row = self.phrase_row = s.row(frame, 61, 12)
        self.wake = self._entry(row, tr("Aktivierungswort", "Wake phrase"), self.word, 0)
        self.reply = self._entry(row, tr("Gesprochene Antwort", "Spoken reply"), self.answer, 1)
        self.fallback = t.label(self.reply.master, size=14, color=MUTED, bg=FIELD)
        self.fallback.bind("<Button-1>", lambda _: self.reply.focus_set())
        self.reply.bind("<FocusIn>", self.changed, add="+")
        row = self.audio_row = s.row(frame, 61)
        left = self._box(row, tr("Mikrofon", "Microphone"), 0)
        key = "Listen.TCombobox"
        t.choice_style(left, key)
        self.menu = InputMenu(left, s.live)
        self.menu.widget.place(y=d(23), relwidth=1)
        right = self._box(row, tr("Sprachausgabe", "Spoken feedback"), 1)
        self.options = ("replies", "ack", "off")
        values = (tr("Antwort und Ergebnisse", "Reply and results"), tr("Nur die Antwort", "Reply only"),
                  tr("Aus", "Off"))
        self.output = ttk.Combobox(right, values=values, font=t.f(14), style=key, width=1,
                                   state="readonly", exportselection=False, takefocus=True)
        self.output.place(relwidth=1, height=d(34), y=d(23))
        self.output.current(self.options.index(self.mode))
        self.output.bind("<<ComboboxSelected>>", self.select)
        self.output.bind("<MouseWheel>", lambda _: "break")
        right.winfo_children()[0].bind("<Button-1>", lambda _: self.output.focus_set())
        self.arrange()
        self.changed()

    def fold(self):
        if self.s.job is None:
            self.expanded = not self.expanded
            self.arrange()

    def arrange(self):
        d = self.s.d
        self.frame.master.configure(height=d(219 if self.expanded else 146))
        if self.expanded:
            self.phrase_row.pack(before=self.audio_row, fill="x", pady=(0,d(12)))
        else:
            self.phrase_row.pack_forget()
        label = tr("Aktivierung", "Activation")
        word = self.word.get().strip()
        if word and not self.expanded:
            label = word if len(word) <= 21 else word[:20] + "…"
        self.toggle.text = ("▾  " if self.expanded else "▸  ") + label
        self.toggle.configure(width=self.toggle.face.measure(self.toggle.text) + d(30))
        self.toggle.draw()

    def select(self, *_):
        if self.s.job is None and self.output.current() >= 0:
            self.mode = self.options[self.output.current()]
        self.changed()

    def busy(self, busy):
        if not self.visible():
            return
        self.wake.configure(state="disabled" if busy else "normal")
        self.output.configure(state="disabled" if busy else "readonly")
        self.reply.configure(state="disabled" if busy or self.mode == "off" else "normal")
        self.menu.set_enabled(not busy)
        self.toggle.set_enabled(not busy)
        self.advanced.set_enabled(not busy)
        self.learn.set_enabled(not busy)
        self.save_button.set_enabled(not busy)

    def changed(self, *_):
        if not self.visible():
            return
        active = self.s.job is None
        from .wake_audio import hybrid_enabled
        trained = self.word.get().strip() == self.saved.word and (self.enrolled or hybrid_enabled(self.saved.word))
        text = (tr("Schnellstart", "Quick wake") if trained else tr("Wort lernen", "Teach phrase"))
        self.learn.text = text
        self.learn.icon = "check" if trained and not self.skip_pattern else "mic"
        self.learn.configure(width=self.learn.face.measure(text) + self.s.d(56))
        self.learn.draw()
        enabled = self.mode != "off"
        self.reply.configure(state="normal" if active and enabled else "disabled")
        focused = str(self.reply.tk.call("focus", "-displayof", str(self.reply)))
        if not enabled or (not self.answer.get() and focused != str(self.reply)):
            label = (live_voice.SAY_YES[self.saved.lang(language())] if enabled else
                     tr("Sprachausgabe aus", "Spoken feedback off"))
            self.fallback.configure(text=label)
            self.fallback.place(x=self.s.d(10), y=0, relwidth=1, width=-self.s.d(19), relheight=1)
            self.fallback.lift()
        else:
            self.fallback.place_forget()
        if not self.expanded:
            if self.dirty:
                self.expanded = True
            self.arrange()
        if self.dirty:
            if not self.save_button.winfo_manager():
                self.save_button.pack(side="right", padx=self.s.d(10))
        else:
            self.save_button.pack_forget()

    @property
    def dirty(self):
        return ((self.word.get().strip(), self.answer.get().strip(), self.mode)
                != (self.saved.word, self.saved.answer, self.saved.mode))

    def read(self):
        word, answer = self.word.get().strip(), self.answer.get().strip()
        if not live_voice.valid_word(word):
            self.wake.focus_set()
            self.s.note(tr("Wähle ein bis fünf Wörter für die Aktivierung. „Stopp“ bleibt zum Beenden reserviert.",
                           "Choose one to five words. Stop is reserved for ending the session."), WARN)
            return
        if not live_voice.safe_line(answer, 100, empty=True):
            self.reply.focus_set()
            self.s.note(tr("Die Antwort darf höchstens 100 Zeichen in einer Zeile enthalten.",
                           "Use up to 100 characters on one line for the reply."), WARN)
            return
        current = self.s.live.voice
        return replace(current, word=word, answer=answer, mode=self.mode,
                       alternate=current.alternate if word == current.word else "")

    def save(self, *_):
        if self.visible() and self.s.job is None and (voice := self.read()):
            try:
                if self.dirty:
                    live_voice.save(voice)
            except (OSError, KeyError, ValueError, RuntimeError):
                self.s.note(tr("Speichern fehlgeschlagen. Prüfe den Zugriff auf den SkyUse-Ordner.",
                               "Could not save. Check access to the SkyUse folder."), WARN)
            else:
                self.s.live.voice = voice
                self.sync(voice)
                self.s.note(tr("Sprachprofil für beide Live-Ansichten gespeichert.",
                               "Voice profile saved for both Live views."), GREEN)
        return "break"

    def configure(self):
        if not self.visible() or self.s.job or not (voice := self.read()):
            return
        live = self.s.live
        self.menu.close()
        live.edit_voice = voice
        try:
            live.voice_settings()
        finally:
            live.edit_voice = None

    def uses_pattern(self, voice):
        from .wake_audio import hybrid_enabled
        return (self.saved.word == voice.word and not self.skip_pattern
                and (self.enrolled or hybrid_enabled(voice.word)))

    def teach(self):
        from .studio_pattern import Pattern
        if not self.visible() or self.s.job or self.listener.pattern or not self.read():
            return
        if not (self.s.companion.get("enabled") is True and self.s.companion.get("local_stt") is True):
            self.listener.setup()
            return
        if self.dirty:
            if not self.s.ask(tr("Änderungen speichern?", "Save changes?"),
                              tr("Speichere zuerst das Wort und die Antwort. Das Mikrofon bleibt noch aus.",
                                 "Save the phrase and reply first. Your microphone stays off.")):
                return
            self.save()
            if self.dirty:
                return
        self.menu.close()
        try:
            self.listener.pattern = Pattern(self)
        except ValueError:
            self.s.note(tr("Wähle das Mikrofon erneut.", "Select the microphone again."), WARN)
