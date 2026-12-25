"""Human labels for model and speech settings. Technical IDs remain isolated to the advanced form."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import studio_commands as spec
from . import studio_recognizer
from .studio_i18n import tr
from .studio_picker import center, modal
from .studio_theme import BASE, BLUE, MUTED, TEXT, WARN, Button


def check_name(value):
    if value == "local":
        return tr("Integrierte Regeln", "Built-in rules")
    if value == "skyuse":
        return tr("Lokales Entscheidungsmodell", "Local decision model")
    return tr("Eigener Dienst", "Custom service")


def speech_name(value):
    return {"parakeet:v3": "Parakeet V3", "canary:180m-flash": "Canary Flash",
            "whisper:small": "Whisper Small", "whisper:turbo": "Whisper Turbo"}.get(
                value, tr("Eigene Spracherkennung", "Custom speech recognition"))


def model_name(value):
    if not value:
        return tr("Direktbefehle ohne KI", "Direct commands without AI")
    _, _, name = value.partition(":")
    name = " ".join(name.rsplit("/", 1)[-1].replace("_", " ").split())
    return name[:28] + ("…" if len(name) > 28 else "") if name else tr("Eigener Dienst", "Custom service")


def summary(s):
    provider = s.provider.get().strip()
    if not provider:
        return model_name(provider)
    return model_name(provider) + "  ·  " + check_name(s.decider.get())


def connection_row(s, row, *, direct=True):
    """Keep the same, visibly actionable connection selector in Task and Live."""
    t, d = s.t, s.d
    value = summary(s) if direct or s.provider.get().strip() else tr("KI auswählen", "Choose AI")
    search = Button(row, t, tr("Lokal suchen", "Find locally"), s.auto_setup, icon="search", height=32)
    search.pack(side="right")
    t.label(row, tr("Verbindung", "Connection"), 13, MUTED, True).pack(side="left", padx=(0,d(12)))
    face = t.f(13, True)
    shown = value
    while shown and face.measure(shown + "…") > d(345):
        shown = shown[:-1]
    if shown != value:
        shown = shown.rstrip() + "…"
    settings = Button(row, t, shown, lambda: s.go("settings"), icon="settings", height=32)
    settings.pack(side="left")
    return settings, search


def select_speech(s, choice):
    """Remember only a deliberate choice from the included local engines."""
    if s.job or s.closing or choice not in ("", *spec.BUNDLED_STT):
        return False
    s.preferred_speech = choice
    s.stt.set(choice or spec.BUNDLED_STT[0])
    try:
        studio_recognizer.save(choice)
    except (OSError, ValueError, RuntimeError):
        s.note(tr("Die Auswahl gilt nur bis zum Schließen. Prüfe den Schreibzugriff auf den SkyUse-Ordner.",
                  "Selection only applies until you close Studio. Check write access to the SkyUse folder."), WARN)
    return True


def speech_step(s):
    """Distinguish a missing extension from a missing pack. An unknown scan proves neither."""
    if not s.companion.get("enabled") or not s.companion.get("local_stt"):
        return "install"
    if s.stt.get() not in spec.BUNDLED_STT:
        return "choose"
    scan = getattr(s, "_local_scan", None)
    if scan is not None and scan.pending:
        return "checking"
    result = getattr(scan, "result", None)
    if result and result.local_stt and s.stt.get() not in result.speech_models:
        if s.stt.get() == getattr(s, "preferred_speech", ""):
            return "download"
        return "choose" if result.speech_models else "download"
    return "ready"


def setup_speech(s):
    if s.job or s.closing:
        return
    step = speech_step(s)
    if step == "install":
        s.install(local=True)
    elif step == "checking":
        s.note(tr("Lokale Spracherkennung wird geprüft.", "Checking local speech recognition."))
    elif step == "choose":
        change_speech(s, offer_download=True)
    elif step == "download":
        s.install_speech()


def change_speech(s, *, offer_download=False):
    if s.job:
        return
    top = modal(s.root, tr("Spracherkennung wählen", "Choose speech recognition"))
    t, d = s.t, s.d
    content = tk.Frame(top, bg=BASE, padx=d(24), pady=d(20))
    content.pack(fill="both", expand=True)
    t.label(content, tr("Lokale Spracherkennung", "Local speech recognition"), 18, bold=True).pack(anchor="w")
    t.label(content, tr("Studio merkt sich deine Auswahl auf diesem Gerät.", "Studio remembers your choice on this device.")
            + " " + tr("Auswählen lädt noch nichts herunter.", "Selecting a model starts no download."),
            13, MUTED, wraplength=d(418)).pack(anchor="w", pady=(d(6),d(12)))
    scan = getattr(getattr(s, "_local_scan", None), "result", None)
    button = None

    def choose(key):
        if select_speech(s, key):
            top.destroy()
            s.render()
            if offer_download and scan and key not in scan.speech_models:
                s.install_speech()

    for key in spec.BUNDLED_STT:
        row = s.row(content, 42, 4)
        label = speech_name(key)
        btn = Button(row, t, label, lambda k=key: choose(k), kind="segment", width=190, height=39,
                     active=s.stt.get() == key)
        btn.pack(side="left")
        if s.stt.get() == key or button is None:
            button = btn
        if scan:
            installed = key in scan.speech_models
            note = tr("Installiert", "Installed") if installed else tr("Download nötig", "Download needed")
        else:
            installed = False
            note = tr("Status unbekannt", "Status unknown")
        t.label(row, note, 13, BLUE if installed else MUTED).pack(side="left", padx=d(12))
    Button(content, t, tr("Abbrechen"), top.destroy, height=34, kind="link").pack(anchor="e", pady=(d(6),0))
    content.configure(width=d(468))
    top.minsize(d(465),d(300))
    center(top,s.root)
    button.focus_set()


def advanced(s):
    if s.job:
        return
    top = modal(s.root, tr("Erweiterte Verbindung", "Advanced connection"))
    t, d = s.t, s.d
    body = tk.Frame(top, bg=BASE, padx=d(24), pady=d(22))
    body.pack(fill="both", expand=True)
    t.label(body, tr("Eigene Modellkennungen", "Custom model IDs"), 18, TEXT, True).pack(anchor="w")
    t.label(body,tr("Für bestehende Freefall-Profile. Keine Schlüssel oder URLs eintragen.",
                    "For existing Freefall profiles. Leave keys and URLs out."),13,MUTED
            ).pack(anchor="w",pady=(d(6),d(14)))
    fields = ((tr("Planung"),s.provider,"vllm:model"),
              (tr("Entscheidung"),s.decider,"local  /  skyuse"),
              (tr("Spracherkennung"),s.stt,"parakeet:v3"))
    values = []
    for label, saved, example in fields:
        row = s.row(body, 36, 8)
        t.label(row, label, 13, MUTED, width=19).pack(side="left")
        value = tk.StringVar(top, value=saved.get())
        edit = t.entry(row, value, width=28)
        edit.pack(side="left",fill="both",expand=True)
        if not values:
            first = edit
        values.append(value)
        t.label(row, example, 12, BLUE, width=17).pack(side="left",padx=(d(12),0))
    info = t.label(body, tr("Lass die Planung für Direktbefehle leer.", "Leave planning blank for direct commands."),
                   13,MUTED)
    info.pack(fill="x",pady=d(8))

    def apply(*_):
        if s.job:
            return
        try:
            result = [spec.model(v.get().strip(), row[0]) if i or v.get().strip() else ""
                      for i,(v,row) in enumerate(zip(values,fields))]
        except ValueError as exc:
            info.configure(text=str(exc), fg=WARN)
            return
        for (_, target, _), value in zip(fields, result):
            if target is s.stt and value in spec.BUNDLED_STT and value != target.get():
                select_speech(s, value)
            else:
                target.set(value)
        s.hosted.set(False)
        s.mode = spec.DRY
        top.destroy()
        s.render()

    row = s.row(body,41)
    Button(row,t,tr("Übernehmen", "Apply"),apply,kind="primary").pack(side="right")
    Button(row,t,tr("Abbrechen"),top.destroy,kind="link").pack(side="right",padx=d(10))
    top.minsize(d(680),d(300))
    center(top,s.root)
    first.focus_set()
