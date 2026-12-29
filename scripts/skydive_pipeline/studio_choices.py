"""Human labels for model and speech settings. Technical IDs remain isolated to the advanced form."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import studio_commands as spec
from . import studio_local_preference, studio_recognizer
from .protected_planner import Checked, require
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


def load_planner(s):
    """Keep the saved choice separate from an explicit one-launch preview."""
    s.preview_planner = None
    s.paused_planner = None
    s.planner_invalid = s.planner_missing = s.planner_recheck = False
    try:
        target, direct, s.planner_recheck = studio_local_preference.state()
        s.planner_missing = s.planner_recheck
        s.saved_planner = None if direct else target
        s.paused_planner = target if direct else None
        s.decider.set(direct or "local")
    except ValueError:
        s.planner_invalid = True
        s.saved_planner = None


def save_planner(s, target, *, direct=None):
    """Publish a selection only after a successful private write or removal."""
    paused = bool(direct and target and target == (s.saved_planner or s.paused_planner))
    recheck = paused and s.planner_recheck
    try:
        studio_local_preference.save(target, direct=direct, recheck=recheck)
    except ValueError:
        s.note(tr("Planerwahl unverändert. Prüfe den Schreibzugriff auf den SkyUse-Ordner.",
                  "Planner unchanged. Check write access to the SkyUse folder."), WARN)
        return False
    s.preview_planner = None
    s.saved_planner = None if direct else target
    s.paused_planner = target if direct else None
    s.planner_invalid = False
    s.planner_recheck = recheck
    s.planner_missing = paused and s.planner_missing
    s.provider.set("")
    s.decider.set(direct or "local")
    s.hosted.set(False)
    s.activate.set(False)
    s.mode = spec.DRY
    s.live.reset()
    if s.saved_planner and s.engine != spec.FREEFALL:
        s.engine = spec.PILOT
    return True


def planner_checked(s, target, success):
    """Keep a failed explicit recheck across pauses, discovery and application restarts."""
    if target is None or target != (s.saved_planner or s.paused_planner):
        return
    s.planner_missing = s.planner_recheck = not success
    try:
        # A check in a second Studio must not overwrite a newer selection.
        original, direct, old = studio_local_preference.state()
        if original == target and old != s.planner_recheck:
            studio_local_preference.save(target, direct=direct, recheck=s.planner_recheck)
    except ValueError:
        s.planner_missing = s.planner_recheck = True
        s.note(tr("Planerwahl unverändert. Prüfe den Schreibzugriff auf den SkyUse-Ordner.",
                  "Planner unchanged. Check write access to the SkyUse folder."), WARN)
    s.planner_status()


def planner_problem(s):
    if s.preview_planner:
        return False
    if s.planner_invalid or s.saved_planner and (s.planner_missing or s.planner_recheck):
        return True
    if isinstance(s.saved_planner, Checked):
        try:
            require(s.saved_planner)
        except (ValueError, OSError):
            return True
    return False


def planner_hint(s):
    if planner_problem(s):
        return tr("Planer prüfen", "Check planner"), WARN
    if s.preview_planner:
        return tr("Einmalig", "One time"), BLUE
    return tr("Gespeichert", "Saved"), BLUE


def planner_error():
    return tr("Planer nicht verfügbar. Prüfe ihn unter „Verbindung“ oder wähle Direktbefehle.",
              "Planner unavailable. Check it in Connection or choose direct commands.")


def task_planner(s):
    """Only engines with an isolated, exact target binding may use this preference."""
    if planner_problem(s):
        raise ValueError(planner_error())
    if s.local_planner and s.engine not in (spec.PILOT, spec.FREEFALL):
        raise ValueError(tr("Wähle für den gespeicherten Planer „Fenster“, „Freefall“ oder Live.",
                            "To use the saved planner, choose Window, Freefall or Live."))
    return s.local_planner


def direct_live(s, text, mic):
    """Only a broken protected binding can offer a disclosed direct-only launch."""
    from .desktop_commands import parse
    return (isinstance(s.saved_planner, Checked) and not s.preview_planner
            and planner_problem(s) and (parse(text) is not None or not text and mic))


def launch_planner(s, args):
    """Review the final launch, including the dedicated planner-free question path."""
    if args[0] not in ("pilot", "live") and tuple(args[:2]) != ("freefall", "run"):
        return None
    from .studio_bound_planner import OPTION
    from .provider_routes import check_args
    if check_args(args):
        return None  # explicitly disclosed external request, no local binding
    if args[0] == "live" and "--text" in args and OPTION not in args and "--provider" not in args:
        from .live_questions import is_question
        pos = args.index("--text") + 1
        if pos < len(args) and is_question(args[pos]):
            return None
    if (args[0] == "live" and OPTION not in args and "--provider" not in args
            and "--watch" not in args and "--ground" not in args and "--prepare-direct" not in args
            and "--decider" in args and args[-1] not in ("--text", "--decider")
            and args[args.index("--decider")+1] == "local"):
        text = args[args.index("--text")+1] if "--text" in args else ""
        if direct_live(s, text, "--mic" in args):
            return None
    target = s.local_planner
    if planner_problem(s) or bool(target) != (OPTION in args):
        raise ValueError(planner_error())
    return target


def summary(s):
    provider = s.provider.get().strip()
    if not provider:
        if s.decider.get() == "skyuse":
            return tr("Direktbefehle", "Direct commands") + "    " + check_name("skyuse")
        return model_name(provider)
    return model_name(provider) + "    " + check_name(s.decider.get())


def connection_row(s, row, *, direct=True):
    """Keep the same, visibly actionable connection selector in Task and Live."""
    t, d = s.t, s.d
    if getattr(s, "planner_invalid", False):
        value = tr("Planer prüfen", "Check planner")
    elif getattr(s, "local_planner", None) and not direct:
        value = tr("Planer für Fenster, Freefall und Live", "Planner for Window, Freefall and Live")
    else:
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
        if (s.local_planner or s.planner_invalid) and result[:2] != [s.provider.get(), s.decider.get()]:
            if not s.ask(tr("Gespeicherten Planer entfernen?", "Remove the saved planner?"),
                         tr("Die eigene Verbindung gilt nur für diese Sitzung.",
                            "The custom connection applies to this session only.")) or not save_planner(s, None):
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
