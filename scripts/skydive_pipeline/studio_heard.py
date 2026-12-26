"""A single, selectable line for the most recent speech transcript in Studio."""
import tkinter as tk
from tkinter import ttk

from .studio_i18n import tr
from .studio_theme import BLUE, FIELD, LINE, MUTED, PINK, Button


def disclosure(*, screen=False):
    if screen:
        return tr("„Zuletzt gehört“ bleibt zunächst verborgen. Eingeblendeter Text kann im Bildschirmbild erscheinen.",
                  "Last heard starts hidden. Text you reveal may appear in the shared screen.")
    return tr("Bis zum Stopp zeigt Studio lokal den zuletzt erkannten Satz, auch ohne Aktivierung.",
              "Until you stop, Studio shows the last recognized phrase locally, even without a match.")


def summary(payload):
    """Only non-textual counts, flags and short machine codes can leave this event reader."""
    data = {}
    for key in ("frames", "requests", "applied", "actions", "elapsed_ms"):
        if type(payload.get(key)) is int and payload[key] >= 0:
            data[key] = payload[key]
    for key in ("check_effect_before_retry", "effect_unknown", "verified", "full_access"):
        if type(payload.get(key)) is bool:
            data[key] = payload[key]
    for key in ("event", "status", "reason", "outcome"):
        value = payload.get(key)
        if isinstance(value, str) and 0 < len(value) <= 64 and value.isascii() and value.replace("_", "").isalpha():
            data[key] = value
    return data


class HeardRow(tk.Frame):
    """Pack with fill="x". The caller owns the session and its clear callback."""

    def __init__(self, parent, studio, clear):
        t, d = studio.t, studio.d
        super().__init__(parent, bg=parent["bg"], height=d(38))
        self.pack_propagate(False)
        self._clear = clear
        self._latest = ""
        self.hidden = False
        self._hide = tr("Ausblenden", "Hide")
        self._show = tr("Anzeigen", "Show")
        self._empty = tr("Noch keine Sprache erkannt", "No speech recognized yet")
        self._hidden_hint = tr("Ausgeblendet", "Hidden")

        t.label(self, tr("Zuletzt gehört", "Last heard"), 12, BLUE, True).pack(side="left", padx=(0, d(10)))
        # Reserve the wider caption so changing visibility never moves the field.
        caption = max((self._show, self._hide), key=t.f(12).measure)
        self.toggle_button = Button(self, t, caption, self.toggle, kind="link", height=32, size=12)
        self.clear_button = Button(self, t, tr("Leeren", "Clear"), self.clear, height=32, size=12)
        self.clear_button.pack(side="right")
        self.toggle_button.pack(side="right", padx=d(4))

        box = tk.Frame(self, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
        box.pack(side="left", expand=True, fill="both", pady=d(1))
        self._shown = tk.StringVar(self)
        self.entry = t.entry(box, self._shown, width=1, state="readonly", readonlybackground=FIELD,
                             exportselection=False)
        self.entry.configure(highlightthickness=0, font=t.f(13))
        self.entry.pack(fill="both", expand=True, padx=d(8))
        self.entry.bind("<FocusIn>", lambda _: box.configure(highlightbackground=PINK))
        self.entry.bind("<FocusOut>", lambda _: box.configure(highlightbackground=LINE))
        self.hint = t.label(self.entry, size=12, color=MUTED)
        style = "Heard.Horizontal.TScrollbar"
        ttk.Style(self).configure(style, arrowsize=d(10), gripcount=0, background=LINE, arrowcolor=MUTED,
                                  troughcolor=FIELD, bordercolor=FIELD, lightcolor=LINE, darkcolor=LINE)
        self.scroll = ttk.Scrollbar(box, orient="horizontal", command=self.entry.xview, style=style,
                                    takefocus=False)
        self.entry.configure(xscrollcommand=self._scroll)
        self._render()

    def _scroll(self, first, last):
        self.scroll.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scroll.pack_forget()
        elif not self.scroll.winfo_manager():
            self.scroll.pack(side="bottom", fill="x", before=self.entry)

    def update_text(self, text):
        value = " ".join(text.splitlines()).replace("\t", " ") if isinstance(text, str) else ""
        if value != self._latest:
            self._latest = value
            self._render()

    def begin(self, *, screen=False):
        """A previous session's visibility choice never reveals text on a shared monitor."""
        self._latest = ""
        self.hidden = screen
        self._render()

    def receive(self, payload):
        if payload == {"event": "wake_match"}:
            # The acoustic gate has no transcript. Never invent one.
            self.update_text(tr("Klangmuster erkannt", "Sound pattern matched"))
            return
        value = payload.get("text")
        if (set(payload) == {"event", "text"} and payload["event"] == "heard" and type(value) is str
                and 0 < len(value) <= 1024 and value.isprintable() and value.strip()):
            self.update_text(value)

    def move_from(self, source):
        self.hidden, self._latest = source.hidden, source._latest
        source.update_text("")
        self._render()

    def toggle(self):
        self.hidden = not self.hidden
        self._render()

    def clear(self):
        if self._latest:
            self.update_text("")
            self._clear()

    def _render(self):
        # Clearing both the selection and the Tk variable keeps hidden speech out of the field.
        self.entry.selection_clear()
        visible = "" if self.hidden else self._latest
        self._shown.set(visible)
        self.entry.configure(takefocus=bool(visible))
        self.entry.icursor(0)
        self.entry.xview_moveto(0)
        if visible:
            self.hint.place_forget()
        else:
            self.hint.configure(text=self._hidden_hint if self.hidden else self._empty)
            self.hint.place(x=0, rely=.5, relwidth=1, anchor="w")
        self.toggle_button.text = self._show if self.hidden else self._hide
        self.toggle_button.draw()
        self.clear_button.set_enabled(bool(self._latest))

    def destroy(self):
        self._latest = ""
        self._shown.set("")
        super().destroy()
