"""Explicit protected planner check, saved selection and one-launch previews."""
from __future__ import annotations

import json
import queue
import re
import tkinter as tk

from .studio_commands import supports_pilot
from .studio_i18n import tr
from .studio_local_endpoint import Target
from .studio_theme import BASE, BLUE, CARD, GREEN, MUTED, WARN, Button


def _available(studio, target):
    from .protected_planner import CHAT

    return (not studio.job and not studio.closing and studio.enabled and supports_pilot(studio.platform)
            and type(target) is Target and target == CHAT and getattr(studio, "discovered_local_target", target) == target)


def open_dialog(studio, target):
    if not _available(studio, target):
        return
    if studio.server_dialog:
        studio.server_dialog.lift()
        return
    studio.server_dialog = _Dialog(studio, target)


def _receipt(target, code, output):
    from .protected_planner import checked

    def unique(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError
        return obj

    if type(code) is not int or code != 0 or not output:
        raise ValueError
    result = json.loads(output, object_pairs_hook=unique)
    if (not isinstance(result, dict) or set(result) != {"success", "text", "vision", "binding"}
            or any(result[k] is not True for k in ("success", "text", "vision"))
            or not isinstance(result["binding"], str) or not re.fullmatch(r"[a-f0-9]{32}", result["binding"])):
        raise ValueError
    return checked(target, result["binding"])


class _Dialog:
    def __init__(self, studio, target):
        self.s, self.target = studio, target
        self.job = self.checked = self.output = None
        self.closing = self.shutdown = self.cancelled = False
        t, d = studio.t, studio.d
        win = self.window = tk.Toplevel(studio.root, bg=BASE)
        win.withdraw()
        win.transient(studio.root)
        title = tr("Geschützten Planer prüfen", "Check protected planner")
        win.title(title)
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", self.close)
        panel = tk.Frame(win, bg=BASE, padx=d(22), pady=d(19))
        panel.pack()
        t.label(panel, title, 21, bold=True).pack(fill="x")
        card = tk.Frame(panel, bg=CARD, padx=d(14), pady=d(11))
        card.pack(fill="x", pady=d(14))
        t.label(card, "vLLM  ·  " + target.model, 15, BLUE, True).pack(fill="x")
        t.label(card, target.url, 13, MUTED).pack(fill="x", pady=(d(4), 0))
        t.label(panel, tr("Die lokale Anmeldung gilt nur für dieses Modell an dieser Adresse. "
                          "Der Test sendet ausschließlich eine Prüfzahl und ein erzeugtes Zahlenbild. "
                          "Bildschirm und Auftrag bleiben privat.",
                          "The local sign-in is bound to this model and address. "
                          "The check sends only a test number and a generated number card. "
                          "Your screen and task stay private."),
                14, wraplength=d(540)).pack(fill="x")
        row = tk.Frame(panel, bg=BASE)
        row.pack(fill="x", pady=d(14))
        self.check = Button(row, t, tr("Zifferntest", "Test digits"), self.start, kind="primary", icon="start")
        self.check.pack(side="left", padx=(0, d(12)))
        self.message = t.label(row, size=13, color=MUTED, wraplength=d(380), height=3)
        self.message.pack(fill="x", expand=True)
        row = tk.Frame(panel, bg=BASE)
        row.pack(fill="x")
        self.cancel = Button(row, t, tr("Schließen", "Close"), self.interrupt)
        self.cancel.pack(side="left")
        self.remember = Button(row, t, tr("Planer speichern", "Save planner"), self.use, kind="primary")
        self.remember.pack(side="right", padx=(d(8), 0))
        self.live = Button(row, t, tr("Einmal zu Live", "Open Live once"), lambda: self.use("live"), kind="link")
        self.live.pack(side="right")
        self.pilot = Button(row, t, tr("Einmal zur Aufgabe", "Open Task once"), lambda: self.use("task"),
                            kind="link")
        self.pilot.pack(side="right", padx=d(8))
        self._status("")
        win.update_idletasks()
        x = studio.root.winfo_rootx() + (studio.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = studio.root.winfo_rooty() + (studio.root.winfo_height() - win.winfo_reqheight()) // 2
        win.geometry(f"+{max(0, x)}+{max(d(30), y)}")
        win.deiconify()
        win.grab_set()
        self.check.focus_set()

    def lift(self):
        self.window.lift()

    def _status(self, message, color=MUTED):
        busy = self.job is not None
        self.message.configure(text=message, fg=color)
        self.check.set_enabled(not busy)
        self.cancel.text = tr("Stopp", "Stop") if busy else tr("Schließen", "Close")
        self.cancel.draw()
        for button in (self.remember, self.pilot, self.live):
            button.set_enabled(not busy and self.checked is not None)

    def _failed(self):
        self.checked = None
        self._status(tr("Prüfung fehlgeschlagen. Prüfe den lokalen Dienst und die zugehörige Anmeldung.",
                        "Check failed. Verify the local service and its sign-in."), WARN)

    def _ready(self):
        return (self.s.server_dialog is self and not self.closing and self.job is None
                and _available(self.s, self.target))

    def start(self):
        if not self._ready():
            return
        self.checked, self.output, self.cancelled = None, "", False
        try:
            self.job = self.s.runner(["planner-check"])
        except (ValueError, OSError, RuntimeError):
            self._failed()
            return
        self._status(tr("Text und Zahlenbild werden geprüft …", "Checking text and the number card…"), BLUE)
        self.window.after(40, self.poll, self.job)

    def poll(self, job):
        if self.job is not job:
            return
        for _ in range(32):
            try:
                tag, chunk = job.events.get_nowait()
            except queue.Empty:
                break
            if tag == "done":
                self.job = None
                output, self.output = self.output, None
                if self.closing:
                    self.close()
                elif self.cancelled or job.stopping:
                    self._status(tr("Prüfung abgebrochen.", "Check cancelled."))
                elif self._ready():
                    try:
                        self.checked = _receipt(self.target, chunk, output)
                    except (ValueError, OSError, RecursionError):
                        self._failed()
                    else:
                        self._status(tr("Beide Tests bestanden. Studio merkt sich den Planer nur mit „Planer speichern“.",
                                        "Both checks passed. Choose “Save planner” to remember it in Studio."), GREEN)
                elif self.s.server_dialog is self:
                    self._failed()
                return
            if tag == "out" and self.output is not None:
                self.output = self.output + chunk if len(self.output) + len(chunk) <= 4096 else None
        self.window.after(40, self.poll, job)

    def use(self, page=None):
        if page in (None, "task", "live") and self.checked is not None and self._ready():
            from .protected_planner import require

            target = self.checked
            try:
                require(target)
            except (ValueError, OSError):
                self._failed()
                return
            if page is None:
                if self.s.use_planner(target):
                    self.close()
                else:
                    self._status(self.s.status["text"], WARN)
            else:
                self.close()
                self.s.use_planner(target, page)

    def interrupt(self):
        if self.job is None:
            return self.close()
        if not self.cancelled:
            # A finished process can already have a successful reply waiting in the queue.
            self.cancelled = True
            self.output = None
            self.job.stop()
            self._status(tr("Prüfung wird beendet …", "Stopping the check…"), WARN)

    def close(self, *_, shutdown=False):
        if self.s.server_dialog is not self:
            return "break"
        self.shutdown |= shutdown
        self.closing = True
        self.checked = None
        if self.job is not None:
            self.interrupt()
            return "break"
        self.s.server_dialog = None
        self.window.grab_release()
        self.window.destroy()
        if self.shutdown:
            self.s.close()
        return "break"
