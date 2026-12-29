"""Pick a local decision model independently of the window planner."""
from __future__ import annotations

import os
from collections import Counter
from urllib.parse import urlsplit
import queue
import threading
import tkinter as tk
from tkinter import ttk

from . import decision_setup as setup, studio_choices, studio_discovery
from .studio_i18n import tr
from .studio_picker import center, modal
from .studio_theme import BASE, FIELD, GREEN, MUTED, TEXT, WARN, Button


def option_names(options):
    """Keep normal choices short and disambiguate equal models before selecting."""
    counts = Counter(t.model for t in options)
    return [t.model if counts[t.model] == 1 else f"{t.model} ({urlsplit(t.url).netloc})" for t in options]


def open_dialog(studio):
    if studio.job or studio.closing:
        return
    try:
        before = setup.current()
    except (ValueError, OSError, RecursionError):
        studio.note(tr("Vorhandene Verbindung geschützt. Prüfe sie mit skyuse model.",
                       "Existing connection protected. Check it with skyuse model."), WARN)
        return
    Dialog(studio, before)


class Dialog:
    def __init__(self, studio, before):
        self.s, self.before = studio, before
        saved = before[1]
        self.busy = self.expanded = False
        self.options = []
        self.scanning = False
        self.pending = queue.SimpleQueue()
        t, d = studio.t, studio.d
        self.top = top = modal(studio.root, tr("Entscheidungsmodell", "Decision model"))
        top.resizable(False, False)
        area = tk.Frame(top, bg=BASE, padx=d(22), pady=d(18))
        area.pack(fill="both", expand=True)
        t.label(area, tr("Lokales Modell hinzufügen", "Add a local model"), 20, TEXT, True).pack(fill="x")
        t.label(area, tr("Zwei Farbfragen prüfen die Auswahl. Es werden weder Bilder noch Ton gesendet.",
                         "Two color questions check your selection. No images or sound are sent."),
                13, MUTED, wraplength=d(540)).pack(fill="x", pady=(d(5), d(14)))
        t.label(area, tr("Modell", "Model"), 13, TEXT, True).pack(fill="x", pady=(0,d(5)))
        row = tk.Frame(area, bg=BASE, width=d(550), height=d(36))
        row.pack(fill="x")
        row.pack_propagate(False)
        self.refresh = Button(row, t, tr("Neu suchen", "Scan again"), self.rescan, height=34)
        self.refresh.pack(side="right", padx=(d(8),0))
        t.choice_style(row, "Decision.TCombobox", compact=True)
        self.combo = ttk.Combobox(row, width=1, style="Decision.TCombobox", state="readonly",
                                  font=t.f(13), exportselection=False)
        self.combo.pack(side="left", fill="both", expand=True)
        self.combo.bind("<<ComboboxSelected>>", self.pick)
        self.combo.bind("<MouseWheel>", lambda _: "break")
        self.endpoint = tk.Frame(area, bg=BASE)
        self.endpoint.pack(fill="x", pady=(d(10),d(4)))
        t.label(self.endpoint, tr("Serveradresse", "Server URL"), 12, MUTED).pack(side="left", padx=(0,d(12)))
        self.address = t.label(self.endpoint, "", 13, TEXT, wraplength=d(394), justify="left")
        self.address.pack(side="left", fill="x", expand=True)
        self.form = tk.Frame(area, bg=FIELD, padx=d(12), pady=d(10))
        self.form.columnconfigure(1, weight=1)
        self.fields = {}
        for i, (name, title) in enumerate((
            ("url", tr("Serveradresse", "Server URL")), ("model", tr("Modell-ID", "Model ID")),
            ("protocol", tr("Protokoll", "Protocol")), ("token_env", tr("Schlüsselvariable", "Key variable")),
            ("checkpoint", tr("Modellstand", "Checkpoint")))):
            t.label(self.form, title, 13, MUTED).grid(row=i, column=0, sticky="w", padx=(0,d(10)))
            var = self.fields[name] = tk.StringVar(top)
            if name == "protocol":
                field = ttk.Combobox(self.form, textvariable=var, state="readonly",
                                     values=("openai", "systemone", "decide"), style="Decision.TCombobox")
                field.bind("<MouseWheel>", lambda _: "break")
            else:
                field = t.entry(self.form, var, width=1)
                if name == "token_env":
                    field.configure(exportselection=False)
            field.grid(row=i, column=1, sticky="ew", pady=d(3), ipady=d(4))
        t.label(self.form, tr("Optional nur den Namen der Schlüsselvariable angeben. Modellstand nur für decide.",
                              "Optional key variable name only. Checkpoint is for decide only."),
                12, MUTED, wraplength=d(510)).grid(row=5, columnspan=2, sticky="w", pady=d(3))
        self.toggle = Button(area, t, "▸  " + tr("Eigener Server", "Custom server"), self.fold,
                             height=32, kind="link")
        self.toggle.pack(anchor="w", pady=d(5))
        self.status = t.label(area, "", 13, MUTED, wraplength=d(540), justify="left")
        self.status.pack(fill="x")
        actions = tk.Frame(area, bg=BASE)
        actions.pack(fill="x", pady=(d(12),0))
        self.add = Button(actions, t, tr("Prüfen und hinzufügen", "Check and add"), self.start,
                          kind="primary", height=38, icon="add")
        self.add.pack(side="right")
        self.reset = Button(actions, t, tr("Automatisch erkennen", "Use automatic detection"),
                            self.automatic, height=34, kind="link")
        if saved and "SKYUSE_MODEL_CONFIG" not in os.environ:
            self.reset.pack(side="left")
        Button(actions, t, tr("Abbrechen", "Cancel"), top.destroy, height=34, kind="link").pack(side="right")
        self.fields["url"].trace_add("write", self.server_changed)
        self.fill(saved)
        self.find()
        center(top, studio.root)

    def server_changed(self, *_):
        # A saved environment reference belongs to this specific server only.
        if self.fields["token_env"].get():
            self.fields["token_env"].set("")
            self.status.configure(text=tr("Server geändert. Schlüsselvariable bei Bedarf neu eingeben.",
                                          "Server changed. Re-enter the key variable if needed."), fg=WARN)

    def fill(self, saved):
        for name, var in self.fields.items():
            var.set(getattr(saved, name, {"url":"http://127.0.0.1:8000/v1", "protocol":"openai"}.get(name,"")))

    def fold(self):
        if self.busy:
            return
        self.expanded = not self.expanded
        if self.expanded:
            self.endpoint.pack_forget()
            self.form.pack(before=self.status, fill="x", pady=(0,self.s.d(6)))
        else:
            self.form.pack_forget()
            if self.options:
                self.endpoint.pack(before=self.toggle, fill="x", pady=(self.s.d(10), self.s.d(4)))
            self.pick()
        self.toggle.text = ("▾  " if self.expanded else "▸  ") + tr("Eigener Server", "Custom server")
        self.toggle.draw()
        self.add.set_enabled(not self.scanning and (self.expanded or bool(self.options)))
        center(self.top, self.s.root)

    def rescan(self):
        if not self.busy:
            studio_discovery._scan(self.s)
            self.find()

    def find(self):
        result = studio_discovery.start_scan(self.s)
        if self.s.closing:
            return
        self.scanning = getattr(self.s._local_scan, "pending", False)
        if self.scanning:
            self.status.configure(text=tr("Suche lokale Modelle …", "Looking for local models…"), fg=MUTED)
            self.refresh.set_enabled(False)
            self.add.set_enabled(False)
            self.top.after(80, self.find)
            return
        self.refresh.set_enabled(True)
        self.options = []
        saved = self.before[1] or setup.published()
        if saved:
            self.options.append(saved)
        for t in (result.decisions if result else ()):
            if not saved or (saved.model, saved.url.rstrip("/").removesuffix("/v1")) != (t.model, t.url.removesuffix("/v1")):
                self.options.append(t)
        self.combo.configure(values=option_names(self.options))
        if self.options:
            self.combo.current(0)
            if not self.expanded:
                self.endpoint.pack(before=self.toggle, fill="x", pady=(self.s.d(10), self.s.d(4)))
                self.pick()
            self.status.configure(text="", fg=MUTED)
        else:
            self.combo.set("")
            self.address.configure(text="")
            self.endpoint.pack_forget()
            self.status.configure(text=tr("Kein Modell gefunden. Gib einen lokalen Server an.",
                                          "No model found. Enter a local server."), fg=MUTED)
            if not self.expanded:
                self.fold()
        self.add.set_enabled(True)

    def pick(self, *_):
        i = self.combo.current()
        if 0 <= i < len(self.options):
            selected = self.options[i]
            self.address.configure(text=selected.url)
            self.fill(None if isinstance(selected, setup.PublishedDecision) else selected)

    def automatic(self):
        if not self.busy and self.s.ask(tr("Automatisch erkennen", "Use automatic detection"),
                tr("Eigene Verbindung entfernen und den Modellmanager verwenden?",
                   "Remove the custom connection and use the model manager?")):
            self.finish(None)

    def start(self):
        if self.busy or self.scanning or self.s.job or self.s.closing:
            return
        try:
            values = {k:v.get() for k,v in self.fields.items()}
            saved = self.before[1]
            index = self.combo.current()
            target = self.options[index] if 0 <= index < len(self.options) else None
            if not self.expanded and isinstance(target, setup.PublishedDecision):
                cfg = target
            else:
                cfg = setup.candidate(**values, previous=saved)
        except ValueError:
            self.status.configure(text=tr("Prüfe lokale Adresse, Modell-ID und Protokoll.",
                                          "Check the local address, model ID and protocol."), fg=WARN)
            return
        self.busy = True
        self.status.configure(text=tr("Prüfe zwei Antworten …", "Checking two answers…"), fg=MUTED)
        for button in (self.add, self.refresh, self.toggle, self.reset):
            button.set_enabled(False)
        self.combo.configure(state="disabled")
        for field in self.form.winfo_children():
            if isinstance(field, (tk.Entry, ttk.Combobox)):
                field.configure(state="disabled")
        def run():
            try:
                setup.check(cfg)
            except Exception:
                self.pending.put(None)
            else:
                self.pending.put(cfg)
        threading.Thread(target=run, daemon=True).start()
        self.top.after(60, self.poll)

    def poll(self):
        try:
            cfg = self.pending.get_nowait()
        except queue.Empty:
            self.top.after(60, self.poll)
            return
        self.busy = False
        self.combo.configure(state="readonly")
        for field in self.form.winfo_children():
            if isinstance(field, (tk.Entry, ttk.Combobox)):
                field.configure(state="readonly" if isinstance(field, ttk.Combobox) else "normal")
        for button in (self.add, self.refresh, self.toggle, self.reset):
            button.set_enabled(True)
        if cfg is None:
            self.status.configure(text=tr("Prüfung fehlgeschlagen. Prüfe Dienst, Modell-ID und Protokoll. Auswahl unverändert.",
                                          "Check failed. Verify service, model ID and protocol. Selection unchanged."), fg=WARN)
        else:
            self.finish(cfg)

    def finish(self, cfg):
        s = self.s
        if s.closing or s.job:
            return
        try:
            setup.commit(self.before, cfg)
        except (OSError, ValueError, RuntimeError, RecursionError):
            self.status.configure(text=tr("Verbindung geändert oder schreibgeschützt. Öffne die Auswahl erneut.",
                                          "Connection changed or read-only. Reopen the selection."), fg=WARN)
            return
        self.top.destroy()
        from skyuse_companion import decision_status
        s.companion["decision"] = decision_status()
        s.checked_decision = cfg
        if cfg and s.enabled and not (s.local_planner or s.provider.get().strip() or s.planner_invalid):
            if not studio_choices.save_planner(s, s.paused_planner, direct="skyuse"):
                s.render()
                return
        s.render()
        if cfg and not isinstance(cfg, setup.PublishedDecision):
            s.note(tr("Modell geprüft und gespeichert. Aktive Planer bleiben unverändert.",
                      "Model checked and saved. Active planners are unchanged."), GREEN)
        else:
            s.note(tr("Automatische Erkennung aktiv.", "Automatic detection enabled."), GREEN)
