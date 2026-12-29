"""Session-only microphone choice. Fetch metadata only while the user is choosing."""
from __future__ import annotations

import json
import queue
from time import monotonic
import tkinter as tk
from tkinter import ttk

from .studio_i18n import tr
from .studio_theme import BLUE, DIM, FIELD, LINE, MUTED, PINK, TEXT, WARN, Button
from .studio_voice import _catalog, _menu_labels, _system_mic as _default


_NOTE, _REFRESH = object(), object()


def _labels(data):
    return _catalog(data)[1]


class _Field(Button):
    warning = False

    def __init__(self, parent, theme, command):
        if not hasattr(theme, "choice_arrows"):
            theme.choice_style(parent, "Listen.TCombobox")
        super().__init__(parent, theme, "", command, width=270, height=34, kind="link", size=14)
        self.configure(bg=FIELD, highlightthickness=1, highlightbackground=LINE, highlightcolor=PINK,
                       width=theme.d(270)-2, height=theme.d(34)-2)

    def draw(self, *_):
        w, h, d = self.winfo_width(), self.winfo_height(), self.t.d
        if w < d(48):
            return
        self.delete("all")
        ink = DIM if not self.enabled else WARN if self.warning else TEXT
        label, = _menu_labels([self.text], self.face.measure, w - d(44))
        self.create_text(d(10), h / 2, anchor="w", fill=ink, font=self.face, text=label)
        ink = DIM if not self.enabled else PINK if self.hover else MUTED
        self.create_image(w-1, h/2, anchor="e", image=self.t.choice_arrows[ink])


class InputMenu:
    def __init__(self, parent, live):
        self.live, self.s, self.t = live, live.s, live.s.t
        self.closed = False
        self.popup = self.job = self.timer = self.missing = None
        self.labels = {}
        self.widget = _Field(parent, self.t, self._open)
        for key in ("<Down>", "<Up>", "<F4>"):
            self.widget.bind(key, self._open)
        self.widget.bind("<Unmap>", lambda _: self._dismiss(), add="+")
        self.widget.bind("<Destroy>", self._destroy)
        self.sync()

    def _selection(self):
        return None if self.live.device is None else (self.live.device, self.live.device_key)

    def sync(self):
        if self.closed:
            return
        key = self._selection()
        text = _default() if key is None else self.labels.get(key, self.live.device_name)
        self.widget.warning = key is not None and (key == self.missing or not text)
        if self.widget.warning:
            text = (text + " (" + tr("nicht verfügbar", "unavailable") + ")" if text else tr("Nicht verfügbar", "Unavailable"))
        self.widget.text = text
        self.widget.draw()

    def set_enabled(self, value):
        if not self.closed:
            if not value:
                self._dismiss()
            self.widget.set_enabled(value)

    def _active(self):
        return not self.closed and self.widget.enabled and not self.s.job and not self.s.closing

    def _open(self, *_):
        if not self._active() or self.popup is not None:
            return "break"
        root = self.widget.winfo_toplevel()
        if root.grab_current() is not None:
            return "break"
        self.popup = tk.Frame(root, bg=LINE, padx=1, pady=1)
        self.tree = ttk.Treeview(self.popup, columns=("name",), show="", selectmode="browse", height=2)
        self.tree.column("name", width=1, minwidth=1)
        self.tree.tag_configure("note", foreground=MUTED)
        self.tree.tag_configure("refresh", foreground=BLUE)
        self.scroll = ttk.Scrollbar(self.popup, command=self.tree.yview, takefocus=False)
        self.tree.configure(yscrollcommand=self.scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        self.popup.bind("<Button-1>", lambda _: self._dismiss(focus=True))
        self.tree.bind("<Button-1>", self._press)
        self.tree.bind("<ButtonRelease-1>", self._release)
        self.tree.bind("<Escape>", self._escape)
        self.tree.bind("<FocusOut>", lambda _: self._dismiss())
        self.tree.bind("<Tab>", self._tab)
        if self.s.platform == "linux":
            self.tree.bind("<ISO_Left_Tab>", self._tab)
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.tree.bind(key, self._choose)
        self._search()
        self.popup.lift()
        self.popup.grab_set()
        self.widget.configure(highlightbackground=PINK)
        self.tree.focus_set()
        return "break"

    def _rows(self, note=None, *, loading=False):
        self.pressed = None
        self.tree.delete(*self.tree.get_children())
        options = [(None, _default())]
        if note:
            options.append((_NOTE, note))
        else:
            options.extend(self.labels.items())
        if not loading:
            options.append((_REFRESH, tr("Neu suchen", "Refresh")))
        root = self.widget.winfo_toplevel()
        above = self.widget.winfo_rooty() - root.winfo_rooty()
        below = root.winfo_height() - above - self.widget.winfo_height()
        row = self.t.d(35)
        count = min(len(options), 7, max(2, (max(above, below)-4) // row))
        self.tree.configure(height=count)
        if count < len(options):
            self.scroll.pack(side="right", fill="y")
        else:
            self.scroll.pack_forget()
        up = below < count * row + 4 and above > below
        self.popup.place(in_=self.widget, rely=0 if up else 1, y=-2 if up else 2,
                         anchor="sw" if up else "nw", relwidth=1, height=count * row + 2)
        self.keys = {}
        selected, current = self._selection(), ""
        width = self.widget.winfo_width() - self.t.d(46)
        labels = _menu_labels([name for _, name in options], self.t.f(13).measure, width)
        for (key, _), label in zip(options, labels):
            tag = "note" if key is _NOTE else "refresh" if key is _REFRESH else "device"
            item = self.tree.insert("", "end", values=(label,), tags=(tag,))
            self.keys[item] = key
            if key == selected or (not current and key in (_NOTE, _REFRESH)):
                current = item
        if current:
            self.tree.selection_set(current)
            self.tree.focus(current)
            self.tree.see(current)

    def _search(self):
        if self.job or not self._active():
            return
        self._rows(tr("Mikrofone werden gesucht …", "Finding microphones…"), loading=True)
        self.buffer = ""
        try:
            self.job = self.s.runner(["voice", "--list"])
        except (OSError, RuntimeError, ValueError):
            self._finish(None)
            return
        self.deadline = monotonic() + 12
        self.timer = self.widget.after(40, self._poll)

    def _poll(self):
        self.timer = None
        if not self.job:
            return
        if not self._active():
            self._dismiss()
            return
        for _ in range(32):
            try:
                kind, chunk = self.job.events.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                try:
                    data = json.loads(self.buffer) if chunk == 0 else None
                except (ValueError, RecursionError):
                    data = None
                self._finish(data)
                return
            if kind == "out":
                self.buffer += chunk
                if len(self.buffer) > 1_048_576:
                    break
        if len(self.buffer) > 1_048_576 or monotonic() >= self.deadline:
            self.job.stop()
            self._finish(None)
            return
        self.timer = self.widget.after(40, self._poll)

    def _finish(self, data):
        self.job, self.buffer = None, ""
        try:
            self.labels = _labels(data)
        except ValueError:
            self._rows(tr("Suche fehlgeschlagen", "Search failed"))
            return
        key = self._selection()
        self.missing = key if key not in self.labels else None
        self.sync()
        self._rows(None if self.labels else tr("Keine Mikrofone gefunden", "No microphones found"))

    def _press(self, event):
        self.pressed = self.tree.identify_row(event.y)
        if self.pressed:
            self.tree.focus(self.pressed)
            self.tree.selection_set(self.pressed)
        return "break"

    def _release(self, event):
        row, self.pressed = self.pressed, None
        if (row and row == self.tree.identify_row(event.y) == self.tree.focus()
                and 0 <= event.x < self.tree.winfo_width()):
            self._choose()
        return "break"

    def _choose(self, *_):
        if not self.popup or not self._active():
            self._dismiss()
            return "break"
        key = self.keys.get(self.tree.focus(), _NOTE)
        if key is _REFRESH:
            self._search()
        elif key is None or key in self.labels:
            self.live.device, self.live.device_key = key or (None, "")
            self.live.device_name = self.labels.get(key, "")
            self.missing = None
            self._dismiss(focus=True)
            self.sync()
            self.live.voice_changed()
        return "break"

    def _escape(self, *_):
        self._dismiss(focus=True)
        if not self.s.job:
            return "break"

    def _tab(self, event):
        self._dismiss()
        target = self.widget.tk_focusPrev() if event.state & 1 else self.widget.tk_focusNext()
        if target:
            target.focus_set()
        return "break"

    def _dismiss(self, *, focus=False):
        if self.timer is not None:
            self.widget.after_cancel(self.timer)
            self.timer = None
        if self.job:
            self.job.stop()
            self.job = None
        self.buffer = ""
        popup, self.popup = self.popup, None
        if popup:
            self.keys = {}
            popup.destroy()
            if not self.closed:
                self.widget.configure(highlightbackground=LINE)
            if focus and self._active():
                self.widget.focus_set()

    def close(self):
        self._dismiss()

    def _destroy(self, *_):
        self.closed = True
        self._dismiss()
        self.labels.clear()
