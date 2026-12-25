"""Edit user-supplied names for one local app. No model or process launch."""
from __future__ import annotations

from .studio_i18n import tr

import tkinter as tk

from . import learning, studio_commands
from .studio_picker import center, modal, table
from .studio_theme import BASE, GREEN, MUTED, WARN, Button


class Nicknames:
    def __init__(self, root, theme, row, refresh):
        self.row, self.refresh = row, refresh
        self.item = studio_commands.item_id(row)
        labels = self.read()
        self.changed = False
        self.top = top = modal(root, tr("Spitznamen"))
        top.resizable(False, False)
        top.protocol("WM_DELETE_WINDOW", self.close)
        top.bind("<Escape>", self.close)
        d = theme.d
        box = tk.Frame(top, bg=BASE, padx=d(24), pady=d(20))
        box.pack()
        theme.label(box, tr("Spitznamen"), 21, bold=True).pack(fill="x")
        theme.label(box, row["name"], 14, MUTED, wraplength=d(440)).pack(fill="x", pady=(d(4),d(16)))
        row_in = tk.Frame(box, bg=BASE)
        row_in.pack(fill="x", pady=(0,d(12)))
        self.value = tk.StringVar(top)
        self.add = Button(row_in, theme, tr("Merken"), self.save, kind="primary", icon="add")
        self.add.pack(side="right", padx=(d(10), 0))
        self.entry = theme.entry(row_in, self.value, width=20)
        self.entry.pack(side="left", fill="both", expand=True)
        self.entry.bind("<Return>", self.save)
        self.value.trace_add("write", lambda *_: self.add.set_enabled(bool(self.value.get().strip())))
        self.add.set_enabled(False)
        panel, self.tree = table(box, theme, (("name", tr("Lokal gespeicherte Namen"), 440, True),), [], lines=4)
        panel.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", self.selected)
        self.status = theme.label(box, "", 12, MUTED, wraplength=d(440))
        self.status.pack(fill="x", pady=d(10))
        buttons = tk.Frame(box, bg=BASE)
        buttons.pack(fill="x")
        self.remove = Button(buttons, theme, tr("Auswahl entfernen"), self.forget)
        self.remove.pack(side="left")
        Button(buttons, theme, tr("Fertig"), self.close, icon="check").pack(side="right")
        self.populate(labels)
        center(top, root)
        self.entry.focus_set()

    def read(self):
        data = learning.nicknames(self.item)
        if data["name"] != self.row["name"]:
            raise ValueError("The indexed application changed.")
        return data["nicknames"]

    def populate(self, labels):
        self.labels = labels
        self.tree.delete(*self.tree.get_children())
        for i, label in enumerate(labels):
            self.tree.insert("", "end", iid=str(i), values=(label,))
        self.remove.set_enabled(False)
        self.status.configure(text=tr("Nur auf diesem Gerät. Bis zu 20 Spitznamen pro App.") if labels else
                              tr("Für diese App sind noch keine Spitznamen gespeichert."), fg=MUTED)

    def selected(self, *_):
        self.remove.set_enabled(bool(self.tree.selection()))

    def save(self, *_):
        try:
            alias = studio_commands.remember_action(self.row, self.value.get())[-1]
        except ValueError:
            self.status.configure(text=tr("Gib einen kurzen Namen ohne Pfad oder Befehl ein."), fg=WARN)
            return "break"
        self.edit(learning.remember, alias)
        return "break"

    def forget(self):
        selection = self.tree.selection()
        if selection:
            self.edit(learning.forget, self.labels[int(selection[0])])

    def edit(self, operation, label):
        try:
            self.read()
            operation(self.item, label)
            self.changed = True
            self.populate(self.read())
        except (OSError, KeyError, RuntimeError, ValueError):
            self.status.configure(text=tr("Der Name ist belegt, ungültig oder das Verzeichnis hat sich geändert."),
                                  fg=WARN)
            return
        self.value.set("")
        self.status.configure(text=tr("Name entfernt.") if operation is learning.forget else
                              tr("Die App ist unter diesem Namen zu finden."), fg=GREEN)
        self.entry.focus_set()

    def close(self, *_):
        self.top.destroy()
        if self.changed:
            self.refresh()
        return "break"
