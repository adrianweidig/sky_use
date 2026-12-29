"""Studio version and a read-only, on-demand stable release check."""
from __future__ import annotations

from datetime import datetime
import platform
import queue
import threading
import tkinter as tk

from . import __version__
from .studio_i18n import tr
from .studio_picker import center, modal
from .studio_theme import BASE, BLUE, CARD, GREEN, LINE, MUTED, TEXT, WARN, Button

BUILD = "2026.12.27.1"


def result_text(info):
    version = info.get("version")
    status = info.get("status")
    if info.get("ok") is True and isinstance(version, str) and version:
        if status == "current":
            return tr("SkyUse ist aktuell.", "SkyUse is up to date."), GREEN
        if status == "ahead":
            return tr("Deine Version ist neuer als die veröffentlichte Version {}.",
                      "Your version is newer than the public release {}.").format(version), GREEN
        if status == "available":
            return tr("Version {} ist verfügbar.", "Version {} is available.").format(version), BLUE
    return tr("Prüfung fehlgeschlagen. Prüfe die Verbindung und versuche es erneut.",
              "The check failed. Check your connection and try again."), WARN


def _check(out):
    try:
        from skyuse_update import check_update
        result = check_update()
    except Exception:
        result = {}
    out.put(result)


class About:
    def __init__(self, studio, products, check=False):
        import skyuse_managed_update
        self.s = studio
        self.top = top = modal(studio.root, tr("Über SkyUse", "About SkyUse"))
        top.resizable(False, False)
        t, d = studio.t, studio.d
        self.waiting = False
        self.out = queue.SimpleQueue()
        panel = tk.Frame(top, bg=BASE, padx=d(24), pady=d(22))
        panel.pack(fill="both", expand=True)
        header = tk.Frame(panel, bg=BASE)
        header.pack(fill="x", pady=(0,d(16)))
        t.logo(header).pack(side="left", padx=(0,d(12)))
        t.label(header, "SkyUse Studio", 23, TEXT, True).pack(fill="x")
        t.label(header, f"Version {__version__}    Build {BUILD}", 13, MUTED).pack(fill="x")
        box = tk.Frame(panel, bg=CARD, padx=d(16), pady=d(12), highlightbackground=LINE, highlightthickness=1)
        box.pack(fill="x")
        try:
            state = skyuse_managed_update.state()
        except (ValueError, OSError, RuntimeError):
            state = {}
        def entry(title, value):
            line = tk.Frame(box, bg=CARD)
            line.pack(fill="x", pady=d(3))
            t.label(line, title, 13, MUTED).pack(side="left")
            t.label(line, value, 13, TEXT, True).pack(side="right", padx=(d(15),0))
        entry(tr("System", "System"), f"{platform.system()} {platform.release()} ({platform.machine()})")
        for name, version, status, ready in products:
            if name == "Freefall":
                entry(name, version if ready and version else status)
        if state.get("managed"):
            entry(tr("Automatische Updates", "Automatic updates"),
                  tr("Ein", "On") if state.get("auto") else tr("Aus", "Off"))
        self.status = t.label(panel, "", 14, TEXT, True, wraplength=d(430))
        self.status.pack(fill="x", pady=(d(18),d(4)))
        self.checked = t.label(panel, "", 12, MUTED, wraplength=d(426))
        self.checked.pack(fill="x")
        self.link = Button(panel, t, tr("Veröffentlichung öffnen", "Open release page"),
                           self.open_release, kind="link", height=30)
        row = tk.Frame(panel, bg=BASE)
        row.pack(fill="x", pady=(d(20),0))
        self.button = Button(row, t, tr("Nach Updates suchen", "Check for updates"), self.begin,
                             kind="primary", width=236)
        self.button.pack(side="left")
        Button(row, t, tr("Schließen", "Close"), top.destroy, width=118).pack(side="right", padx=(d(62),0))
        self.row = row
        last = getattr(studio, "_last_release", None) or state.get("last") or {}
        if isinstance(last, dict) and last.get("current") == __version__ and last.get("status") in (
                "available", "current", "ahead", "error"):
            self.finish(last)
        else:
            self.status.configure(text=tr("Aktualisierungen", "Updates"))
            self.checked.configure(text=tr("Bei GitHub nach der neuesten stabilen Version suchen.",
                                           "Check GitHub for the latest stable release."))
        if check:
            self.begin()
        center(top, studio.root)
        self.button.focus_set()

    def begin(self):
        if self.waiting:
            return
        self.waiting = True
        self.link.pack_forget()
        self.status.configure(text=tr("Suche nach Updates …", "Checking for updates…"), fg=BLUE)
        self.checked.configure(text=tr("Die Prüfung installiert keine Dateien.", "The check does not install files."))
        self.button.set_enabled(False)
        threading.Thread(target=_check, args=(self.out,), daemon=True).start()
        self.top.after(100, self.poll)

    def poll(self):
        try:
            info = self.out.get_nowait()
        except queue.Empty:
            self.top.after(100, self.poll)
            return
        info = dict(info, checked_at=int(datetime.now().timestamp()), current=__version__)
        self.s._last_release = info
        self.finish(info)

    def finish(self, info):
        self.waiting = False
        self.button.set_enabled(True)
        message, color = result_text(info)
        self.status.configure(text=message, fg=color)
        try:
            when = datetime.fromtimestamp(info["checked_at"]).strftime("%d.%m.%Y  %H:%M")
        except (KeyError, TypeError, OSError, ValueError, OverflowError):
            when = "–"
        self.checked.configure(text=tr("Letzte Prüfung", "Last checked") + "   " + when)
        if info.get("status") == "available" and info.get("release_url"):
            self.link.pack(before=self.row, anchor="w", pady=(self.s.d(5), 0))

    def open_release(self):
        import webbrowser
        from skyuse_update import _release_url
        info = self.s._last_release
        webbrowser.open(_release_url(info["release_url"], "tag", info["tag"]))
