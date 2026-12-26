"""One read-only setup scan per Studio window. Every test and selection is explicit."""
from __future__ import annotations

from dataclasses import dataclass
import queue
import threading
import tkinter as tk
from tkinter import ttk

from .local_discovery import Discovery, discover
from . import studio_choices
from .studio_commands import BUNDLED_STT
from .studio_i18n import tr
from .studio_local_endpoint import SERVERS, Target, default_url
from .studio_local_model import LocalModelDialog
from .studio_theme import BASE, BLUE, FIELD, GREEN, MUTED, WARN, Button


@dataclass
class _Scan:
    pending: bool = True
    result: Discovery | None = None
    protected: Target | None = None
    timer: str | None = None

    def candidates(self):
        ordinary = self.result.planners if self.result else ()
        extra = self.protected
        if not extra:
            return ordinary
        # A second provider label must never bypass the protected verification.
        return (extra, *(t for t in ordinary if (t.url, t.model) != (extra.url, extra.model)))

    def suggestion(self):
        if not self.result or self.protected or self.result.ambiguous:
            return None
        return self.result.recommended


def _read(out, protected):
    """Worker thread. The queue is the only return path to Tk."""
    try:
        result = discover()
    except Exception:
        result = None
    extra = None
    if callable(protected):
        try:
            candidate = protected()
            if isinstance(candidate, Target) and candidate.model:
                extra = Target(candidate.server, candidate.url, candidate.model)
        except Exception:
            pass
    out.put((result, extra))


def cancel_scan(studio):
    """Release our Tk timer without waiting for the background checks."""
    state = getattr(studio, "_local_scan", None)
    if state is not None and state.timer is not None:
        studio.root.after_cancel(state.timer)
        state.timer = None
    studio._local_scan = None
    studio.discovered_local_target = None


def _saved_candidate(studio, state):
    saved = getattr(studio, "saved_planner", None) or getattr(studio, "paused_planner", None)
    if not saved:
        return None
    for candidate in state.candidates():
        if (candidate.url, candidate.model) == (saved.url, saved.model):
            return candidate
    return None


def _collect(studio, state, out):
    state.timer = None
    if studio.closing or studio._local_scan is not state:
        return
    try:
        result, extra = out.get_nowait()
    except queue.Empty:
        state.timer = studio.root.after(60, _collect, studio, state, out)
        return
    state.pending = False
    state.result = result
    state.protected = studio.discovered_local_target = extra
    saved = getattr(studio, "saved_planner", None) or getattr(studio, "paused_planner", None)
    if saved and result and saved.url in {default_url(server) for server in SERVERS}:
        # Discovery covers only the preset URLs. Absence of a manually entered
        # custom URL says nothing about reachability. Never adopt a substitute.
        studio.planner_missing = (getattr(studio, "planner_recheck", False)
                                  or _saved_candidate(studio, state) is None)
        studio.planner_status()
    if isinstance(studio.server_dialog, _Dialog):
        studio.server_dialog.show_scan(state)
    if getattr(studio, "page", None) == "listen" and not studio.job:
        studio.listener.speech_changed()


def _scan(studio):
    cancel_scan(studio)
    state = studio._local_scan = _Scan()
    out = queue.SimpleQueue()
    try:
        threading.Thread(target=_read, args=(out, getattr(studio, "discover_protected_local", None)),
                         name="SkyUse discovery", daemon=True).start()
    except RuntimeError:
        out.put((None, None))
    state.timer = studio.root.after(60, _collect, studio, state, out)
    return state


def start_scan(studio):
    """Call on entering Connection. Repainting or revisiting the page reuses the result."""
    if studio.closing:
        return None
    state = getattr(studio, "_local_scan", None) or _scan(studio)
    return state.result


def open_dialog(studio):
    if studio.job or studio.closing:
        return
    if studio.server_dialog:
        studio.server_dialog.lift()
        return
    start_scan(studio)
    studio.server_dialog = _Dialog(studio)


def _current(studio, state):
    return (not studio.job and not studio.closing and studio.enabled
            and state is studio._local_scan and not state.pending)


def _choose_speech(studio, state, spec):
    if (_current(studio, state) and state.result and state.result.local_stt
            and spec in BUNDLED_STT and spec in state.result.speech_models):
        studio_choices.select_speech(studio, spec)


def _verify(studio, state, target):
    """Leave validation, consent and selection to the existing checkers."""
    if (studio.server_dialog is None or not _current(studio, state) or target not in state.candidates()
            or state.protected != studio.discovered_local_target):
        return
    if target == state.protected:
        check = getattr(studio, "verify_protected_local", None)
        if callable(check):
            studio.server_dialog.close()
            check(target)
        return
    studio.server_dialog.close()
    checker = studio.server_dialog = LocalModelDialog(studio)
    checker.select_server(target.server)
    checker.url.set(target.url)
    checker.model.set(target.model)
    checker.start(True)


def _summary(result):
    tags = [tr("Freefall bereit", "Freefall ready") if result.freefall
            else tr("Freefall einrichten", "Set up Freefall")]
    if result.wsl:
        tags.append(tr("WSL läuft", "WSL running"))
    # Planner discovery is cached for the window. Short-lived decision leases
    # belong to Connection, where the user can refresh their current state.
    return "    ·    ".join(tags)


class _Dialog(tk.Toplevel):
    def __init__(self, studio):
        self.s = studio
        t, d = studio.t, studio.d
        super().__init__(studio.root, bg=BASE)
        self.withdraw()
        self.transient(studio.root)
        self.title(tr("Lokale Einrichtung", "Local setup"))
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self.close)
        panel = tk.Frame(self, bg=BASE, padx=d(22), pady=d(19))
        panel.pack(fill="both", expand=True)
        row = tk.Frame(panel, bg=BASE)
        row.pack(fill="x")
        t.label(row, tr("Lokale Einrichtung", "Local setup"), 21, bold=True).pack(side="left")
        self.rescan = Button(row, t, tr("Erneut suchen", "Scan again"), self.refresh, icon="search", height=34)
        self.rescan.pack(side="right")
        self.status = t.label(panel, color=MUTED)
        self.status.pack(fill="x", pady=(d(6), d(14)))
        box = tk.Frame(panel, bg=FIELD)
        box.pack(fill="x")
        self.list = ttk.Treeview(box, columns=("model", "server", "source"), show="headings",
                                 selectmode="browse", height=4)
        for key, title, width in (
            ("model", tr("Planer", "Planner"), 315),
            ("server", tr("Server", "Server"), 180),
            ("source", tr("Auswahl", "Selection"), 146),
        ):
            self.list.column(key, width=d(width), anchor="w")
            self.list.heading(key, text=title, anchor="w")
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.list.yview)
        scroll.pack(side="right", fill="y")
        self.list.configure(yscrollcommand=scroll.set)
        self.list.pack(fill="x")
        self.list.bind("<<TreeviewSelect>>", self.pick)
        self.empty = t.label(box, color=MUTED, wraplength=d(585))
        self.detail = tk.StringVar(self)
        self.address = t.entry(panel, self.detail, state="readonly", readonlybackground=FIELD,
                               exportselection=False)
        self.address.pack(fill="x", ipady=d(6), pady=(d(6), d(14)))
        self.speech = tk.Frame(panel, bg=BASE, width=d(655), height=d(44))
        self.speech.pack_propagate(False)
        if studio.enabled:
            t.label(panel, tr("Spracherkennung für diese Sitzung", "Speech recognition for this session"),
                    15, bold=True).pack(fill="x")
            self.speech.pack(fill="x", pady=d(4))
        t.label(panel, tr("Der Test sendet vier zufällige Ziffern als Text und als Bild. "
                          "Der lokale Server kann dabei ein Modell laden. Nutze nur einen vertrauten Dienst.",
                          "The test sends four random digits as text and as an image. "
                          "The local server may load a model. Only use a trusted service."),
                13, MUTED, wraplength=d(650)).pack(fill="x", pady=(d(4), d(15)))
        row = tk.Frame(panel, bg=BASE)
        row.pack(fill="x")
        Button(row, t, tr("Schließen", "Close"), self.close).pack(side="left")
        self.check = Button(row, t, tr("Planer prüfen", "Check planner"), self.verify,
                            icon="check", kind="primary")
        if studio.enabled:
            self.check.pack(side="right")
            Button(row, t, tr("Manuell eintragen", "Enter manually"), lambda: self.route(studio.local_server),
                   kind="link").pack(side="right", padx=d(8))
        else:
            Button(row, t, tr("Freefall einrichten", "Set up Freefall"),
                   lambda: self.route(studio.install), kind="primary", icon="add").pack(side="right")
        self.show_scan(studio._local_scan)
        self.update_idletasks()
        x = studio.root.winfo_rootx() + (studio.root.winfo_width() - self.winfo_reqwidth()) // 2
        y = studio.root.winfo_rooty() + (studio.root.winfo_height() - self.winfo_reqheight()) // 2
        self.geometry(f"+{max(0, x)}+{max(d(30), y)}")
        self.deiconify()
        self.grab_set()
        self.list.focus_set()

    def refresh(self):
        if (self.s.server_dialog is self and not self.scan.pending
                and not self.s.job and not self.s.closing):
            self.show_scan(_scan(self.s))

    def show_scan(self, state):
        self.scan = state
        self.rescan.set_enabled(not state.pending)
        self.list.delete(*self.list.get_children())
        self.empty.place_forget()
        self.targets = state.candidates()
        saved = _saved_candidate(self.s, state)
        suggestion = saved or state.suggestion()
        for index, target in enumerate(self.targets):
            label = tr("Geschützt", "Protected") if target == state.protected else (
                tr("Gespeichert", "Saved") if target == saved else
                tr("Vorschlag", "Suggested") if target == suggestion else "")
            server = tr("OpenAI-kompatibel", "OpenAI-compatible") if target.server == "openai-compatible" else (
                SERVERS[target.server][0])
            self.list.insert("", "end", iid=str(index), values=(target.model, server, label))
            if target == suggestion:
                self.list.selection_set(str(index))
                self.list.focus(str(index))
        if state.pending:
            text = tr("Suche lokale Planer und Sprachmodelle …", "Looking for local planners and speech models…")
            self.status.configure(text=text, fg=BLUE)
        elif not state.result:
            text = tr("Suche fehlgeschlagen. Bitte erneut versuchen.", "Scan failed. Try again.")
            self.status.configure(text=text, fg=WARN)
        else:
            text = tr("Kein Planer gefunden. Starte deinen lokalen Server und suche erneut.",
                      "No planner found. Start your local server and scan again.")
            self.status.configure(text=_summary(state.result), fg=GREEN if state.result.freefall else MUTED)
        if not self.targets:
            self.empty.configure(text=text)
            self.empty.place(x=self.s.d(14), rely=.55, anchor="w")
        self.pick()
        self.show_speech()

    def pick(self, *_):
        selection = self.list.selection()
        self.target = self.targets[int(selection[0])] if selection else None
        self.detail.set(f"{self.target.url}  ·  {self.target.model}" if self.target else
                        tr("Wähle einen Planer für den Test.", "Select a planner to test.") if self.targets else "")
        self.address.xview_moveto(0)
        checkable = self.target is not None and (self.target != self.scan.protected or
                                                 callable(getattr(self.s, "verify_protected_local", None)))
        self.check.set_enabled(checkable and _current(self.s, self.scan))

    def show_speech(self):
        for child in self.speech.winfo_children():
            child.destroy()
        self.speech_buttons = {}
        result = self.scan.result
        if not result or not self.s.enabled:
            return
        if not result.local_stt or not result.speech_models:
            label = (tr("Sprachmodell laden", "Download speech model") if result.local_stt
                     else tr("Lokale Sprache einrichten", "Set up local speech"))
            Button(self.speech, self.s.t, label, lambda: self.route(self.s.install_speech),
                   icon="mic", kind="link", height=34).pack(side="left")
            return
        for spec in result.speech_models:
            label = studio_choices.speech_name(spec)
            button = Button(self.speech, self.s.t, label, lambda s=spec: self.speak(s), kind="segment",
                            height=34, active=spec == self.s.stt.get())
            button.pack(side="left", padx=self.s.d(2))
            self.speech_buttons[spec] = button

    def speak(self, spec):
        if self.s.server_dialog is self:
            _choose_speech(self.s, self.scan, spec)
            # Keep keyboard focus on the same button when the choice changes.
            for name, button in self.speech_buttons.items():
                button.active = name == self.s.stt.get()
                button.draw()

    def verify(self):
        if self.s.server_dialog is self:
            _verify(self.s, self.scan, self.target)

    def route(self, command):
        if self.s.server_dialog is self and not self.s.job and not self.s.closing:
            self.close()
            command()

    def close(self, *_, shutdown=False):
        if self.s.server_dialog is not self:
            return "break"
        self.s.server_dialog = None
        self.grab_release()
        self.destroy()
        if shutdown:
            self.s.close()
        return "break"
