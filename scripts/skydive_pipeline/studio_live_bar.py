"""Compact view of an already authorized Studio Live job. No independent runner or input hooks."""
from __future__ import annotations

import tkinter as tk

from .studio_i18n import tr
from .studio_theme import BASE, BLUE, FIELD, GREEN, LINE, MUTED, PINK, TEXT, WARN, Button, mark


class LiveBar(tk.Toplevel):
    """Use the native title bar for keyboard focus, dragging and window management."""

    def __init__(self, live):
        self.live, self.s, self.owner = live, live.s, live.s.job
        root, t, d = self.s.root, self.s.t, self.s.d
        self.original = root.state()
        self.closed = False
        self.trace = None
        super().__init__(root, bg=BASE)
        live.bar = self
        self.withdraw()
        try:
            name = live.window.get("app", "")
            self.title("SkyUse Live" + ("    " + name[:48] if isinstance(name, str) and name.isprintable() and name else ""))
            self.resizable(False, False)
            self.attributes("-topmost", True)
            self.protocol("WM_DELETE_WINDOW", self.stop)
            self.bind("<Escape>", self.stop)
            self.bind("<Destroy>", self._disposed, add="+")
            if hasattr(t, "_window_icons"):
                self.iconphoto(False, *t._window_icons)

            self._header(t, d)
            self._controls(t, d)
            if live.mic.get():
                from .studio_heard import HeardRow
                self.heard_row = HeardRow(self, self.s, lambda: None)
                self.heard_row.pack(fill="x", padx=d(12), pady=(0, d(4)))
                self.heard_row.move_from(live.heard_row)
            self.trace = live.text.trace_add("write", self.refresh)
            self.refresh()
            # A managed window keeps its taskbar entry, title and keyboard navigation.
            # Do not position it over the centre of the selected application.
            width = min(d(618), root.winfo_screenwidth() - d(28))
            x = max(0, (root.winfo_screenwidth() - width) // 2)
            self.geometry(f"{width}x{d(136 if live.mic.get() else 94)}+{x}+{d(48)}")
            self.answer_box = t.label(self, "", 14, TEXT, wraplength=width-d(36), anchor="w", justify="left")
            self.answer_box.configure(textvariable=live.answer)
            self.show_answer()
            self.deiconify()
            root.withdraw()
            self.entry.icursor(live.entry.index("insert"))
            self.entry.focus_set()
        except tk.TclError:
            self.dismiss()
            raise

    def show_answer(self):
        d = self.s.d
        height = d(136 if self.live.mic.get() else 94)
        if self.live.answer.get():
            self.answer_box.pack(fill="x", padx=d(16), pady=(0, d(12)))
            self.update_idletasks()
            height += self.answer_box.winfo_reqheight() + d(14)
        else:
            self.answer_box.pack_forget()
        self.geometry(f"{min(d(618), self.s.root.winfo_screenwidth()-d(28))}x{height}")

    def _header(self, t, d):
        live = self.live
        top = tk.Frame(self, bg=BASE, height=d(36))
        top.pack(fill="x", padx=d(12), pady=(d(3), 0))
        top.pack_propagate(False)
        emblem = tk.Canvas(top, width=d(22), height=d(22), bg=BASE, bd=0, highlightthickness=0)
        emblem.pack(side="left", padx=(0, d(8)))
        mark(emblem, "live", 0, 0, d(22), PINK)
        self.restore = Button(top, t, "Studio", self.dismiss, icon="window", kind="link", height=30)
        self.restore.pack(side="right")
        self.mic = t.label(top, size=12, color=MUTED)
        self.mic.pack(side="right", padx=(0, d(9)))
        mode = tr("Steuerung", "Control") if live.apply.get() else tr("Hinweise", "Guidance")
        if live.shared_provider:
            mode = live.shared_provider
        t.label(top, mode, 12, PINK if live.apply.get() else BLUE, True).pack(side="right", padx=d(8))
        self.status = t.label(top, size=13, bold=True)
        self.status.pack(side="left", fill="x", expand=True)
        self.status.bind("<Configure>", self._fit)

    def _fit(self, *_):
        # A long translation still has to fit beside the scope and mic state.
        width, label = self.status.winfo_width(), self.status["text"]
        if width <= 1:
            return
        for size in (13, 12, 11):
            font = self.s.t.f(size, True)
            if font.measure(label) <= width:
                break
        if str(self.status["font"]) != str(font):
            self.status.configure(font=font)

    def _controls(self, t, d):
        row = tk.Frame(self, bg=BASE, height=d(40))
        row.pack(fill="x", padx=d(12), pady=(d(2), d(12)))
        row.pack_propagate(False)
        self.end = Button(row, t, tr("Stopp (Esc)", "Stop (Esc)"), self.stop,
                          icon="stop", kind="danger", height=39)
        self.end.pack(side="right")
        self.send = Button(row, t, tr("Senden", "Send"), self.submit,
                           icon="arrow", kind="primary", height=39)
        self.send.pack(side="right", padx=d(8))
        field = tk.Frame(row, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
        field.pack(side="left", fill="both", expand=True)
        self.entry = t.entry(field, self.live.text, width=1, exportselection=False)
        self.live.composer.attach(self.entry)
        self.entry.configure(highlightthickness=0)
        self.entry.pack(fill="both", expand=True, padx=d(10))
        self.entry.bind("<Return>", self.submit)
        self.entry.bind("<KP_Enter>", self.submit)
        self.entry.bind("<FocusIn>", lambda _: field.configure(highlightbackground=PINK))
        self.entry.bind("<FocusOut>", lambda _: field.configure(highlightbackground=LINE))
        self.hint = t.label(self.entry, tr("Folgeauftrag …", "Next request…"), 14, MUTED)
        self.hint.bind("<Button-1>", lambda _: self.entry.focus_set())

    def active(self):
        return (not self.closed and self.live.bar is self and self.owner is not None
                and self.s.job is self.owner and self.s.operation == "live" and not self.owner.stopping)

    def refresh(self, *_):
        if self.closed:
            return
        live = self.live
        value = live.text.get()
        if value:
            self.hint.place_forget()
        else:
            self.hint.place(x=self.s.d(4), rely=.5, anchor="w")
        # No event payload can upgrade a permission. Show actual listening
        # separately from the permission to resume after a task.
        if live.mic.get() and live.waiting:
            self.mic.configure(text=tr("Mikrofon", "Microphone"), fg=GREEN if live.listening else MUTED)
        elif live.mic.get() and live.listening:
            self.mic.configure(text=tr("Mikro an", "Mic on"), fg=GREEN)
        elif live.mic.get():
            self.mic.configure(text=tr("Mikro pausiert", "Mic paused"), fg=MUTED)
        else:
            self.mic.configure(text=tr("Mikro aus", "Mic off"), fg=MUTED)
        self.send.set_enabled(self.active() and live.action.enabled and bool(value.strip()))
        label, color = live.state["text"], live.state["fg"]
        if live.listening and label == tr("Mikrofon aktiv", "Microphone on"):
            label = tr("Bereit für einen Auftrag", "Ready for a request")
        if live.pending:
            label, color = tr("Auftrag übermittelt.", "Request sent."), BLUE
        if live.awaiting_view:
            label, color = tr("Zur Bildfrage ins Fenster wechseln", "Switch windows for the image question"), WARN
        elif live.paused and not live.activate.get():
            label, color = tr("Pausiert. Zielfenster öffnen", "Paused. Return to the app"), WARN
        self.status.configure(text=label, fg=color)
        self._fit()

    def submit(self, *_):
        # A late Return from a destroyed view can never start another session.
        if self.active() and self.send.enabled:
            self.live.submit()
        return "break"

    def stop(self, *_):
        if self.active():
            self.s.stop()
        self.dismiss()
        return "break"

    def _disposed(self, event):
        if event.widget is self and self.trace is not None:
            self.live.text.trace_remove("write", self.trace)
            self.trace = None

    def dismiss(self):
        if self.closed:
            return
        if self.active() and hasattr(self, "heard_row"):
            self.live.heard_row.move_from(self.heard_row)
        self.closed = True
        live, root = self.live, self.s.root
        if live.bar is self:
            live.bar = None
            live.compact.set(False)
        cursor = self.entry.index("insert") if hasattr(self, "entry") else None
        self.destroy()
        if not self.s.closing:
            root.deiconify()
            if self.original == "zoomed":
                root.state("zoomed")
            if cursor is not None and live.entry.winfo_exists():
                live.entry.icursor(cursor)
                live.entry.focus_set()
