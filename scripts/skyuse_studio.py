"""SkyUse Studio. Opening the window checks local installation metadata only."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import queue
import re
import sys
from pathlib import Path

if __package__ in ("", None):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from skydive_pipeline import learning, studio_commands as spec
from skydive_pipeline.studio_i18n import LANGUAGES, language, load_language, set_language, tr
from skydive_pipeline.studio_process import Runner

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk
    from skydive_pipeline.studio_theme import (
        BASE, SIDE, CARD, FIELD, LINE, DIM, MUTED, TEXT, PINK, BLUE, GREEN, WARN,
        Button, Card, Theme, segments,
    )
    from skydive_pipeline.studio_picker import Picker, center, modal, table
    from skydive_pipeline.studio_nicknames import Nicknames
    from skydive_pipeline.studio_tutorial import Tutorial
    from skydive_pipeline.studio_live import Live
    from skydive_pipeline.studio_listen import Listener
    from skydive_pipeline import studio_choices, studio_recognizer
except ImportError:
    tk = None


PAGES = {
    "task": ("Aufgabe", "Neue Aufgabe", "Beschreibe dein Ziel und lege fest, was SkyUse sehen darf."),
    "live": ("Live", "Live", "Wähle die Ansicht und steuere SkyUse mit Text oder Stimme."),
    "listen": ("Live", "Live", "Wähle, wie du SkyUse ansprichst und was danach passieren soll."),
    "learn": ("Lernmodus", "Lernmodus", "Finde installierte Programme über ein lokales Verzeichnis."),
    "memory": ("Gedächtnis", "Lokales Gedächtnis", "Entscheide, welche Informationen SkyUse auf diesem Gerät behalten darf."),
    "settings": ("Verbindung", "Verbindung", "Wähle den Planer und die Spracherkennung. Zugangsdaten bleiben außerhalb von Studio."),
    "tutorial": ("Tutorial", "SkyUse ausprobieren", "Übe mit Beispieldaten. Dein Bildschirm und dein Mikrofon bleiben aus."),
}
SOURCES = ((spec.TEXT, "Text", "text"), (spec.MIC, "Mikrofon", "mic"), (spec.WAV, "WAV", "folder"))
PAGE_SIZE = 10


def decision_note(info):
    state = info.get("state")
    if state in ("ready", "configured"):
        source = tr("Modellmanager meldet Bereitschaft") if state == "ready" else tr("Lokaler Dienst eingerichtet, noch ungeprüft")
        caps = info.get("capabilities") or ()
        inputs = tr("Text und Bild") if "image" in caps else tr("Text", "Text")
        if "motion_facts" in caps:
            inputs += "    " + tr("Bewegungsdaten", "Motion data")
        return f"{source}    {inputs}"
    if state == "missing":
        return tr("Füge ein lokales Modell hinzu oder wähle einen Dienst im Modellmanager.",
                  "Add a local model or select a service in your model manager.")
    if state == "checking":
        return tr("Dienststatus wird geprüft …", "Checking service status…")
    reason = {"expired":tr("Dienstmeldung abgelaufen."),
              "off":tr("Entscheidungsdienst ausgeschaltet."), "disabled":tr("Modellwahl deaktiviert."),
              "untrusted":tr("Dienst nicht freigegeben."), "invalid":tr("Dienstmeldung ungültig."),
              "remote":tr("„skyuse“ benötigt einen lokalen Dienst.")}.get(state)
    if reason:
        if state in ("expired", "off", "invalid"):
            return reason + " " + tr("Prüfe die Auswahl im Modellmanager.", "Check the selection in your model manager.")
        return reason + " " + tr("Die integrierten Regeln sind verfügbar.", "Built-in rules are available.")
    return tr("Dienststatus unbekannt. Prüfe den Status erneut.", "Service status unknown. Check again.")


MODES = ((spec.DRY, "Trockenlauf"), (spec.LIVE, "Live"))
NATIVE_MODES = ((spec.DRY, "Trockenlauf"), (spec.GUIDE, "Anleiten"), (spec.BACKGROUND, "Hintergrund"))
REASONS = {
    "focus_denied": "Windows hat den Fokuswechsel abgelehnt. Prüfe das Zielfenster, bevor du fortfährst.",
    "target_not_in_foreground": "Aktiviere das Ziel über „Fenster beim Start in den Vordergrund holen“.",
    "provider_unavailable": "Anbieter oder Schlüssel unter „Verbindung“ prüfen.",
    "external_model_requires_allow_hosted": "Externe Anbieter sind für den Ausschnitt unter „Verbindung“ gesperrt.",
    "provide_a_planner_for_this_task": "Wähle unter „Verbindung“ einen Planer oder setze einen Direktbefehl als Beispiel ein.",
    "companion_required": "Nutze einen lokalen Direktbefehl oder richte Freefall unter „Verbindung“ ein.",
    "needs_input": "Die Sitzung benötigt deine Entscheidung. Prüfe die letzte Ausgabe.",
    "action_unconfirmed_check_effect": "Aktion unbestätigt. Prüfe den Zustand vor weiteren Eingaben.",
    "preview_no_target": "Ziel nicht eindeutig. Wähle einen Ausschnitt mit vollständig sichtbarem Ziel.",
    "preview_changed": "Ziel hat sich verändert. Prüfe das Fenster und wähle den Ausschnitt neu.",
    "stale_target": "Das Bild hat sich vor der Eingabe verändert. Prüfe das Ziel erneut.",
    "manual_stop": "Eingaben angehalten. Prüfe das Ziel, bevor du fortfährst.",
    "invalid_local_sequence": "Nutze einen Befehl pro Zeile mit Anführungszeichen. Zum Beispiel „Weiter“ anklicken.",
    "missing_local_condition": "Ergänze zwischen den Aktionen ein sichtbares Zwischenziel wie Warte auf „Titel“.",
    "label_timeout": "Zwischenziel nicht rechtzeitig sichtbar. Die folgenden Eingaben wurden gestoppt.",
    "label_ambiguous": "Zwischenziel mehrfach sichtbar. Wähle einen kleineren Ausschnitt.",
    "label_uncertain": "Zwischenziel nicht eindeutig lesbar. Die folgenden Eingaben wurden gestoppt.",
    "label_unavailable": "Zwischenziel konnte nicht geprüft werden. Keine weiteren Eingaben.",
    "select_a_visible_window": "Das Zielfenster ist nicht sichtbar. Wähle das Fenster erneut.",
    "input_ownership_lost": "Eingaben gestoppt. Überprüfe, wer das Fenster bedient.",
    "target_changed": "Das Zielfenster hat sich geändert. Wähle den Ausschnitt neu.",
    "interrupted": "Sitzung unterbrochen.",
    "dictation_wav": "Nutze eine 16-Bit-PCM-WAV mit bis zu 30 Sekunden, mono oder stereo.",
    "dictation_model": "Unter „Verbindung“ lokale Sprache einrichten und das Sprachmodell laden.",
    "dictation_empty": "Keine eindeutige Eingabe erkannt. Der bisherige Entwurf bleibt erhalten.",
    "dictation_timeout": "Zeit abgelaufen. Das Mikrofon ist aus und der Entwurf bleibt erhalten.",
    "dictation_cancelled": "Diktat abgebrochen. Der Entwurf bleibt erhalten.",
    "dictation_microphone": "Mikrofon nicht verfügbar. Prüfe Gerät und Mikrofonberechtigung.",
    "dictation_failed": "Lokale Spracherkennung fehlgeschlagen. Prüfe das Sprachmodell unter „Verbindung“.",
}


def diagnostic_hint(rows):
    """Find a concrete cause in the last turn. A later success clears earlier warnings."""
    from skydive_pipeline.studio_live import feedback
    for _, *codes in reversed(rows):
        if "missing_result" in codes and "studio_stop" not in codes:
            return tr("Live endete ohne Ergebnis. Prüfe vor dem Wiederholen, was die App übernommen hat.",
                      "Live ended without a result. Check what the app did before retrying.")
        for code in reversed(codes):
            if code in ("input_overflow", "input_short_block", "input_too_old"):
                return tr("Ton unvollständig. Der Auftrag wurde verworfen. Prüfe dein Mikrofon.",
                          "Audio was incomplete. The request was discarded. Check your microphone.")
            if code in ("input_open_failed", "input_device_changed", "input_stalled", "input_disconnected"):
                return tr(REASONS["dictation_microphone"])
            if code in ("speech_unavailable", "standby_failed", "output_failed"):
                return tr("Die Antwort war nicht hörbar. Prüfe Stimme und Lautsprecher.",
                          "The reply could not play. Check the voice and speakers.")
            if code == "wake_missed":
                return tr("Aktivierungswort nicht erkannt", "Wake phrase not recognized")
            if code == "microphone_busy":
                return tr("Ein anderes SkyUse-Fenster hört bereits zu.", "Another SkyUse window is listening.")
            if code in ("dictation_failed", "dictation_model", "focus_denied", "target_changed"):
                return tr(REASONS[code])
            if code in ("vision_needs_view", "vision_unavailable", "vision_waiting_view", "vision_wait_expired",
                        "full_access_required", "input_unavailable", "app_check_unavailable",
                        "app_check_unclear", "command_expired", "echo_ignored", "wake_profile_unavailable",
                        "app_not_found", "ambiguous_target", "folder_unavailable", "ambiguous_window",
                        "window_not_found", "window_outside_screen", "choose_input_window",
                        "no_speech", "provide_a_planner_for_this_task", "unsupported_request"):
                return feedback({"reason": code})
            if code in ("acoustic_match", "wake_match", "output_ok", "recognized", "command_detected",
                        "draft", "verified", "applied", "working", "guided", "found"):
                return None
    return None


def safe_log(raw):
    """Keep raw Studio output in memory only. Live timings use a separate code allowlist."""
    value = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", raw)
    value = re.sub(r"""(?i)(bearer|api[_-]?key|token|password)["'\s:=]+[^\s,;]+""", r"\1 •••", value)
    return re.sub(r"\b(?:sk-|ghp_)[a-zA-Z0-9_-]{8,}", "•••", value)[-16000:]


def shortened(text, size=60):
    return text if len(text) <= size else text[:size-1] + "…"


def installation_rows(data):
    """Only show the two product versions and installation state in the overview."""
    from skydive_pipeline import __version__

    def version(value):
        if (isinstance(value, str) and len(value) <= 48
                and re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}(?:(?:a|b|rc)[0-9]+|[-+][A-Za-z0-9.-]+)?", value)):
            return value
        return ""

    if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
        return ()
    profile = data.get("profile", "studio")
    if profile not in ("core", "studio", "voice-only") or (profile == "core" and data["enabled"]):
        return ()
    skyuse = {"core":"SkyUse Core", "studio":"SkyUse Studio", "voice-only":"SkyUse Voice"}[profile]
    skyuse_version = version(data.get("skyuse_version")) or __version__
    # Older companions reported only the bundled Freefall version under 'version'.
    freefall_version = version(data.get("freefall_version", data.get("version")))
    ready = tr("Einsatzbereit", "Ready")
    state = ready if data["enabled"] else tr("Nicht aktiviert", "Not enabled")
    if profile == "core":
        state = tr("In SkyUse Core nicht enthalten", "Not included in SkyUse Core")
    return ((skyuse, skyuse_version, ready, True),
            ("Freefall", freefall_version, state, data["enabled"]))


def pilot_status(result, mode):
    """Keep accepted input, an observed goal and a dry run distinct."""
    dry = mode == spec.DRY
    if result.get("reason") == "goal_not_observed" or result.get("outcome") == "unverified":
        return tr("Erfolgszeile nicht erkannt. Prüfe den Zustand vor dem nächsten Versuch."), WARN
    if result.get("effect_unknown") is True:
        return tr("Wirkung der Eingabe unklar. Prüfe das Ergebnis vor dem nächsten Versuch."), WARN
    if result.get("outcome") != "completed":
        return tr("Sitzung beendet. Der Erfolg ist nicht bestätigt."), WARN
    if result.get("verified") is True:
        message = tr("Ziel bereits sichtbar.") if result.get("applied")==0 else tr("Erfolgszeile bestätigt.")
        return (tr("Trockenlauf beendet. ") if dry else "") + message, GREEN
    if dry:
        return tr("Trockenlauf mit {} geplanten Aktionen beendet.", "Dry run finished with {} planned actions.").format(result.get("actions", 0)), MUTED
    if result.get("applied")==0:
        return tr("Keine Eingaben ausgeführt. Ergebnis nicht separat bestätigt."), MUTED
    return tr("Ausgeführt, Ergebnis nicht separat bestätigt."), MUTED


class Studio:
    def __init__(self, root, *, platform=sys.platform, runner=Runner, auto_status=True, open_live=False,
                 open_listen=False, voice_only=False):
        self.root, self.platform, self.runner = root, platform, runner
        self.voice_only = voice_only
        self.auto_status = auto_status
        self.tray = self.headset_process = self.about_dialog = None
        self.t = Theme(root)
        self.d = d = self.t.d
        self.page, self.mode, self.source = "task", spec.DRY, spec.TEXT
        if open_listen or voice_only:
            self.page = "listen"
        elif open_live and spec.supports_pilot(platform):
            self.page = "live"
        self.live_tab = "live" if self.page == "live" else "listen"
        self.engine = spec.PILOT if spec.supports_pilot(platform) else spec.NATIVE
        self.has_screen = platform in ("win32","darwin")
        self.target, self.size, self.region = {}, (), ()
        self.companion, self.catalog, self.found, self.mac = {}, {}, [], {}
        self.job, self.closing, self.draft, self.editor, self.log = None, False, "", None, ""
        self.installation_checked = False
        self.server_dialog = None
        self.connection_expanded = False
        self.preferred_speech = studio_recognizer.load()
        self.provider, self.decider = tk.StringVar(root), tk.StringVar(root, "local")
        studio_choices.load_planner(self)
        self.stt = tk.StringVar(root, self.preferred_speech or spec.BUNDLED_STT[0])
        self.audio, self.private, self.query = tk.StringVar(root), tk.StringVar(root), tk.StringVar(root)
        self.success_label = tk.StringVar(root)
        self.activate, self.hosted, self.pipewire = (tk.BooleanVar(root) for _ in range(3))
        if platform == "linux" and not spec.supports_pilot(platform):
            self.pipewire.set(True)
        self.search_term = ""
        self.catalog_offset = 0
        self.search_after = self.search_read = self.search_pool = None
        self.tutorial, self.live = Tutorial(self), Live(self)
        self.listener = Listener(self)
        self.query.trace_add("write", self.invalidate)
        root.bind("<Destroy>",self.dispose_search,add="+")
        root.title("SkyUse Voice" if voice_only else "SkyUse Studio")
        root.geometry(f"{d(1112)}x{d(738)}")
        root.minsize(d(1040),d(710))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.sidebar = tk.Frame(root, bg=SIDE, width=d(206))
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        tk.Frame(root, bg=LINE, width=1).pack(side="left", fill="y")
        body = tk.Frame(root, bg=BASE, padx=d(33), pady=d(24))
        body.pack(fill="both", expand=True)
        self._sidebar()
        row = self.row(body, 64, bottom=22)
        self.title = self.t.label(row, size=28, bold=True)
        self.title.place(x=0, y=d(1))
        self.subtitle = self.t.label(row, size=14, color=MUTED)
        self.subtitle.place(x=0, y=d(44))
        self.state = self.t.label(row, size=12, color=GREEN, bold=True)
        self.state.pack(side="right", anchor="n", pady=d(12))
        self.live_modes = tk.Frame(row, bg=FIELD, padx=d(3))
        self.mode_buttons = {}
        self.agent_button = None
        footer = tk.Frame(body, bg=BASE, height=d(40))
        footer.pack(side="bottom", fill="x")
        footer.pack_propagate(False)
        self.details = Button(footer, self.t, tr("Details", "Details"), self.show_log, kind="link", height=32)
        self.details.pack(side="right")
        self.reconnect = Button(footer,self.t,tr("Verbindung"),lambda: self.go("settings"),kind="link",height=32)
        self.abort = Button(footer,self.t,tr("Stopp"),self.stop,icon="stop",kind="danger",height=32)
        self.status = self.t.label(footer, size=12, color=MUTED)
        self.status.pack(side="left", fill="x", expand=True)
        self.panel = tk.Frame(body, bg=BASE)
        self.panel.pack(fill="both", expand=True)
        mod = "Command" if platform == "darwin" else "Control"
        for i, key in enumerate(PAGES, start=1):
            root.bind(f"<{mod}-Key-{i}>", lambda e, name=key: self.go(name))
        root.bind(f"<{mod}-Return>", self.primary)
        root.bind("<Escape>", lambda e: self.stop())
        root.bind("<F1>", lambda e: self.go("tutorial"))
        self.render()
        self.note(self.idle_note())
        if auto_status:
            self.refresh()

    def row(self, parent, height, bottom=0):
        line = tk.Frame(parent, bg=parent["bg"], height=self.d(height))
        line.pack(fill="x", pady=(0,self.d(bottom)))
        line.pack_propagate(False)
        return line

    def card(self, height, bottom=14, **kw):
        card = Card(self.panel, self.t, height, **kw)
        card.pack(fill="x", pady=(0,self.d(bottom)))
        return card.body

    def _sidebar(self):
        side, t, d = self.sidebar, self.t, self.d
        self.keys = "⌘" if self.platform == "darwin" else tr("Strg")
        for child in side.winfo_children():
            child.destroy()
        brand = tk.Frame(side, bg=SIDE)
        brand.pack(fill="x", padx=d(22), pady=(d(27),d(29)))
        t.logo(brand).pack(side="left", padx=(0,d(10)))
        t.label(brand, "SkyUse", 22, bold=True).pack(fill="x")
        t.label(brand, "V O I C E" if self.voice_only else "S T U D I O", 10, PINK, True).pack(fill="x")
        self.nav = {}
        # Keep every entry aligned even with fractional scaling and long labels.
        available = d(206) - 2*d(14) - d(56)
        size = next((pt for pt in (14,13) if all(t.f(pt,True).measure(tr(p[0])) <= available
                                                  for p in PAGES.values())),12)
        for key, (title, *_) in PAGES.items():
            if key == "listen" or self.voice_only and key not in ("live","settings"):
                continue
            button = Button(side,t,tr(title),lambda name=key: self.go(self.live_tab if name == "live" else name), kind="nav", icon=key,
                            size=size, height=47, aligned=True)
            button.pack(fill="x", padx=d(14), pady=d(3))
            self.nav[key] = button
        info = tk.Frame(side, bg=SIDE)
        info.pack(side="bottom", fill="x", padx=d(20), pady=d(16))
        self.install_state = t.label(info, size=12, bold=True)
        self.install_state.pack(fill="x", pady=(0,d(6)))
        tk.Frame(info, height=1, bg=LINE).pack(fill="x", pady=(0,d(7)))
        self.about_button = Button(info, t, tr("Über SkyUse", "About SkyUse"), self.about,
                                   kind="link", height=31)
        self.about_button.pack(fill="x")
        if self.platform == "win32":
            self.background_button = Button(info, t, tr("In den Hintergrund", "Run in background"),
                                            self.background, kind="link", height=31, size=12)
            self.background_button.pack(fill="x", pady=(0,d(5)))
            self.background_button.set_enabled(bool(self.tray and self.tray.visible))
        for key, action in ((self.keys+" + 2 / 3","Live"),(self.keys+" + ↵",tr("Starten")),("Esc",tr("Stoppen"))):
            row = self.row(info,27)
            t.label(row,key,12,MUTED).pack(side="left")
            t.label(row,action,12,DIM).pack(side="right")
        language_button = Button(info, t, LANGUAGES[language()] + "   ▾", self.language_menu,
                                 kind="segment", icon="world", height=37, active=True)
        language_button.pack(fill="x", pady=(d(15),0))
        self.language_buttons = [language_button]

    def background(self):
        if self.tray:
            self.tray.hide()

    def about(self, check=False):
        from skydive_pipeline.studio_about import About
        previous = self.about_dialog
        if previous and previous.top.winfo_exists():
            previous.top.lift()
            if check:
                previous.begin()
        elif not self.root.grab_current():
            self.about_dialog = About(self, installation_rows(self.companion), check)

    def headset(self):
        import os
        import subprocess
        import skyuse_companion
        from skydive_pipeline.studio_meter import command
        if self.job or self.closing or self.root.grab_current():
            return
        if self.headset_process and self.headset_process.poll() is None:
            self.note(tr("Der Mikrofontest ist bereits offen.", "Microphone test is already open."))
            return
        home = Path(__file__).resolve().parents[1]
        try:
            cfg = skyuse_companion.ready(home)
            if not cfg:
                raise RuntimeError
            exe = skyuse_companion.python_path(home, cfg)
            env = os.environ.copy()
            if self.live.device is not None:
                command((self.live.device, self.live.device_key))
                env["SKYUSE_MIC_DEVICE"] = str(self.live.device)
                env["SKYUSE_MIC_DEVICE_KEY"] = self.live.device_key
            file = home / "scripts" / "skydive_pipeline" / "studio_headset.py"
            self.headset_process = subprocess.Popen(
                [str(exe), "-I", "-B", "-X", "utf8", str(file)], cwd=home, env=env,
                creationflags=subprocess.CREATE_NO_WINDOW)
        except (ValueError, KeyError, OSError, RuntimeError):
            self.note(tr("Prüfe die lokale Spracherkennung und das ausgewählte Mikrofon.",
                         "Check local speech recognition and your selected microphone."), WARN)

    def language_menu(self):
        if self.job:
            return
        anchor = self.language_buttons[0]
        menu = tk.Menu(anchor, tearoff=False, relief="flat", borderwidth=0, bg=CARD, fg=TEXT,
                       font=self.t.f(13), activebackground=FIELD, activeforeground=PINK)
        for code, name in LANGUAGES.items():
            prefix = "✓  " if code == language() else "     "
            menu.add_command(label=prefix + name, command=lambda c=code: self.change_language(c))
        # Windows and macOS can keep a native popup posted after tk_popup returns.
        # The menu belongs to the old button and is destroyed on a language switch.
        prior = getattr(self, "_languages", None)
        if prior is not None and prior.winfo_exists():
            prior.destroy()
        self._languages = menu
        menu.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty(), list(LANGUAGES).index(language()))

    def change_language(self, code):
        if self.job or code == language():
            return
        self.cancel_search()
        saved = set_language(code, persist=True)
        self._sidebar()
        self.details.text = tr("Details", "Details")
        self.details.draw()
        self.reconnect.text = tr("Verbindung")
        self.reconnect.configure(width=self.reconnect.face.measure(self.reconnect.text)+self.d(20))
        self.reconnect.draw()
        self.abort.text = tr("Stopp", "Stop")
        self.abort.draw()
        self.render()
        if self.page == "learn":
            self.refresh_catalog()
        if saved:
            self.note(tr("Sprache gespeichert.", "Language saved."))
        else:
            self.note(tr("Sprache nur für diese Sitzung geändert.",
                         "Language changed for this session only."), WARN)

    @property
    def enabled(self):
        return self.companion.get("enabled") is True

    @property
    def local_planner(self):
        return self.preview_planner or self.saved_planner

    def idle_note(self):
        if self.page == "listen":
            return tr("Mikrofonwahl und Zugriff gelten nur für diese Sitzung.",
                      "Microphone and access choices apply only to this session.")
        return tr("SkyUse erfasst aktuell weder Bildschirm noch Mikrofon.")

    def note(self, text, color=MUTED):
        self.reconnect.pack_forget()
        self.status.configure(text=shortened(" ".join(str(text).split()),94), fg=color)

    def set_busy(self, busy):
        for btn in (*self.nav.values(), *self.language_buttons, *self.mode_buttons.values()):
            btn.set_enabled(not busy)
        label, color = (tr("●   Aktiv"), PINK) if busy else (tr("●   Inaktiv", "●   Idle"), MUTED)
        self.state.configure(text="" if self.page in ("listen", "live") else label, fg=color)
        if self.editor is not None:
            self.editor.config(state="disabled" if busy else "normal")
        if busy and self.page not in ("task", "live", "listen"):
            self.abort.pack(side="right",before=self.status)
        else:
            self.abort.pack_forget()
        if hasattr(self, "action") and self.action.winfo_exists():
            self.action.set_enabled(not busy)
        if self.page == "settings":
            self.agent_button.set_enabled(not busy)
            self.decision_refresh.set_enabled(not busy)
            self.decision_add.set_enabled(not busy)
            self.more_button.set_enabled(not busy)
            self.decision_view()
        if self.page == "task" and self.local_planner and getattr(self,"planner_reset",None) and self.planner_reset.winfo_exists():
            self.planner_reset.set_enabled(not busy)
        if self.page == "task":
            for button in getattr(self, "connection_buttons", ()):
                if button.winfo_exists():
                    button.set_enabled(not busy)
        if hasattr(self, "stop_button") and self.stop_button.winfo_exists():
            self.stop_button.set_enabled(busy)
        if self.page == "live":
            self.live.busy(busy)
        elif self.page == "listen":
            self.listener.busy(busy)

    def go(self, page, *, local_planner=None):
        if self.voice_only and page not in ("live", "listen", "settings"):
            return "break"
        if self.job:
            return "break"
        if (self.preview_planner or self.page in ("live", "listen")) and self.page == page and local_planner is None:
            return "break"
        switching = self.page in ("listen", "live") and page in ("listen", "live")
        if switching:
            device = self.live.device, self.live.device_key, self.live.device_name
            if self.page == "listen" and self.listener.profile and self.listener.profile.dirty:
                # Keep the draft in this view until it is explicitly saved.
                if not self.ask(tr("Änderungen speichern?", "Save changes?"),
                                tr("Aktivierungswort und Antwort für beide Live-Ansichten speichern?",
                                   "Save the wake phrase and reply for both Live views?")):
                    return "break"
                self.listener.profile.save()
                if self.listener.profile.dirty:
                    return "break"
        self.cancel_search()
        reset_note = self.page in ("listen", "tutorial") or page == "listen" or self.reconnect.winfo_manager()
        if self.page == "live":
            self.live.reset()
        if self.page == "listen" and page != "listen":
            self.listener.reset()
        if switching:
            self.live.device, self.live.device_key, self.live.device_name = device
        if self.local_planner and local_planner is None:
            self.mode = spec.DRY
            self.hosted.set(False)
            self.activate.set(False)
            if self.preview_planner:
                self.note(tr("Bisherige Verbindung wiederhergestellt.", "Previous connection restored."))
        self.preview_planner = local_planner
        self.found, self.search_term, self.catalog_offset = [], "", 0
        self.page = page
        if reset_note:
            self.note(self.idle_note())
        self.render()
        if page == "learn":
            self.refresh_catalog()
        elif page == "settings":
            self.refresh()
        return "break"

    def render(self):
        if self.editor is not None:
            self.draft = self.editor.get("1.0", "end-1c")
            self.editor = None
        for child in self.panel.winfo_children():
            child.destroy()
        if self.agent_button is not None:
            self.agent_button.destroy()
            self.agent_button = None
        self.live_modes.pack_forget()
        for button in self.mode_buttons.values():
            button.destroy()
        self.mode_buttons.clear()
        if self.page in ("live", "listen"):
            self.live_tab = self.page
            for name, label in (("listen", tr("Nur Stimme", "Voice only")),
                                ("live", tr("Mit Bildschirm", "With screen"))):
                button = Button(self.live_modes, self.t, label, lambda name=name: self.go(name),
                                active=name == self.page, kind="segment", size=13, height=32)
                button.pack(side="left", pady=self.d(3))
                self.mode_buttons[name] = button
            self.live_modes.pack(side="right", anchor="n")
        for name, button in self.nav.items():
            button.active = name == ("live" if self.page == "listen" else self.page)
            button.draw()
        _, title, subtitle = PAGES[self.page]
        self.title.configure(text=tr(title))
        self.subtitle.configure(text=tr(subtitle))
        self.install_state.configure(text=tr("Freefall installiert", "Freefall installed") if self.enabled else tr("Freefall einrichten"),
                                     fg=GREEN if self.enabled else WARN)
        if self.page == "memory":
            from skydive_pipeline.studio_memory import memory_page
            memory_page(self)
        else:
            {"task":self.task_page, "learn":self.learn_page, "settings":self.settings_page,
             "live":self.live.render, "listen":self.listener.render, "tutorial":self.tutorial.render}[self.page]()
        self.set_busy(bool(self.job))

    def select(self, attr, value):
        if self.job:
            return
        if attr == "engine" and value != self.engine:
            self.preview_planner = None
            self.mode, self.source = spec.DRY, spec.TEXT
            self.activate.set(False)
        elif attr == "source" and value != self.source:
            self.mode = spec.DRY
            self.activate.set(False)
            self.hosted.set(False)
        elif attr == "mode" and value != spec.LIVE:
            self.activate.set(False)
        setattr(self, attr, value)
        self.render()

    def group(self, row, attr, options):
        segments(row,self.t,options,getattr(self,attr),lambda v: self.select(attr,v)).pack(side="right")

    def primary(self, _event=None):
        if self.page == "listen":
            self.listener.submit()
            return "break"
        if self.page == "live":
            self.live.submit()
            return "break"
        if self.job:
            return "break"
        if self.page == "task":
            self.start()
        elif self.page == "learn":
            self.find()
        elif self.page == "tutorial":
            self.tutorial.primary()
        elif self.page == "memory":
            return "break"
        else:
            self.go("task")
        return "break"

    def task_page(self):
        t,d = self.t, self.d
        pilot, native = self.engine == spec.PILOT, self.engine == spec.NATIVE
        card = self.card(205)
        row = self.row(card, 39, 12)
        t.label(row, tr("Dein Auftrag"), 17, bold=True).pack(side="left")
        draft = self.source != spec.TEXT and self.engine != spec.FREEFALL
        self.group(row,"source",[(value,tr(label),icon) for value,label,icon in SOURCES])
        if self.source == spec.TEXT:
            entry = tk.Text(card, font=t.f(16), bg=FIELD, fg=TEXT, insertbackground=PINK,
                            wrap="word", height=2, padx=d(14), pady=d(11), relief="flat",
                            highlightthickness=1, highlightbackground=LINE, highlightcolor=PINK,
                            undo=True, selectbackground=LINE, selectforeground=TEXT)
            self.editor = entry
            entry.insert("1.0", self.draft)
            entry.pack(fill="both", expand=True)
            entry.bind("<Tab>", lambda e: self.traverse(entry, True))
            entry.bind("<Shift-Tab>", lambda e: self.traverse(entry, False))
            entry.bind("<Command-Return>" if self.platform == "darwin" else "<Control-Return>", self.primary)
            hint = t.label(entry, tr("Was soll SkyUse für dich tun?"), 15, DIM)
            hint.bind("<Button-1>", lambda e: entry.focus_set())
            def placeholder(*_):
                if entry.focus_get() == entry or entry.get("1.0","end-1c"):
                    hint.place_forget()
                else:
                    hint.place(x=d(3), y=d(3))
            entry.bind("<FocusIn>", placeholder)
            entry.bind("<FocusOut>", placeholder)
            def updated(*_):
                if entry.edit_modified():
                    entry.edit_modified(False)
                    placeholder()
            entry.bind("<<Modified>>", updated)
            entry.edit_modified(False)
            placeholder()
            row = self.row(card,32)
            t.label(row, tr("Direktbefehl oder Ziel") if pilot else tr("Ziel in eigenen Worten"),12,MUTED).pack(side="left")
            Button(row,t,tr("Beispiel einsetzen"),self.example,kind="link",height=30).pack(side="right")
            from skydive_pipeline import studio_words
            self.word_check = Button(row, t, studio_words.check_label(), lambda: studio_words.review(self),
                                     kind="link", height=30)
            self.word_check.pack(side="right")
        else:
            area = tk.Frame(card,bg=FIELD,padx=d(16),pady=d(9))
            area.pack(fill="both",expand=True)
            if self.source == spec.MIC:
                t.label(area,tr("Das Mikrofon bleibt bis zur Freigabe aus."),15,bold=True).pack(fill="x")
                t.label(area,tr("Ein Diktat bis zur ersten Sprechpause, höchstens 20 Sekunden.") if draft else
                        tr("Beschreibe nach dem Start, was auf dem Bildschirm passieren soll."),13,MUTED
                        ).pack(fill="x",pady=d(9))
            else:
                Button(area,t,tr("WAV auswählen"),self.pick_audio,icon="folder").pack(side="right")
                t.label(area,shortened(Path(self.audio.get()).name or tr("Keine Datei gewählt"),47),15,bold=True
                        ).pack(fill="x")
                t.label(area,tr("16-Bit-PCM für bis zu 30 Sekunden") if draft else tr("WAV-Datei mit 16-Bit-PCM"),
                        13,MUTED).pack(fill="x",pady=d(9))
            Button(area,t,tr("Spracherkennung wählen","Choose speech recognition"),
                   lambda:studio_choices.change_speech(self),icon="settings",height=32).pack(anchor="w")
        card = self.card(202)
        row = self.row(card,39,9)
        t.label(row,tr("Steuerung"),17,bold=True).pack(side="left")
        engines = [(spec.FREEFALL,"Freefall")] if self.has_screen else []
        if spec.supports_pilot(self.platform):
            engines.insert(0,(spec.PILOT,tr("Fenster", "Window")))
        if self.platform in ("win32","linux"):
            engines.append((spec.NATIVE,tr("System-App", "System app")))
        self.group(row,"engine",engines)
        row = self.row(card,38,3)
        if pilot:
            Button(row,t,tr("Ansicht wählen", "Choose view"),self.pick_window,icon="window").pack(side="left",padx=(0,d(12)))
            if self.source == spec.TEXT:
                self.open_live_button = Button(row, t, tr("In Live öffnen", "Open in Live"),
                                               self.review_in_live, kind="link", height=32)
                self.open_live_button.pack(side="right")
            label = tr("Noch kein Bereich ausgewählt")
            if self.target:
                x,y,w,h = self.region
                label = tr("{0}    {1} × {2} ab ({3}, {4})", "{0}    {1} × {2} at ({3}, {4})").format(shortened(self.target.get("app") or "App",28), w, h, x, y)
            t.label(row,label,14,TEXT if self.target else MUTED).pack(side="left",fill="x",expand=True)
            line = self.row(card,34)
            t.check(line,tr("Fenster in den Vordergrund holen"),self.activate).pack(side="left")
            t.label(line,tr("Erfolgszeile (optional)"),13,MUTED).pack(side="left",padx=(d(24),d(12)))
            t.entry(line,self.success_label,width=14).pack(side="left",fill="both",expand=True)
        elif native:
            t.label(row,tr("Nur diese App"),13,MUTED).pack(side="left",padx=(0,d(14)))
            t.entry(row,self.private).pack(side="left",fill="x",expand=True,ipady=d(8))
            if self.platform == "linux":
                t.check(row,"Wayland",self.pipewire).pack(side="right",padx=(d(10),0))
            t.label(card,tr("Ohne App-Namen erfasst der Client den Bildschirm. Im Hintergrund ist der Name erforderlich."),
                    13,WARN).pack(fill="x",pady=d(5))
        else:
            t.label(row,tr("Gesamter Bildschirm"),15,WARN,True).pack(side="left")
            if self.platform == "darwin":
                Button(row,t,tr("Mac-App"),lambda: self.go("settings"),kind="link").pack(side="right")
            t.label(card,tr("Auch im Trockenlauf entstehen Bilder. Schließe vorher vertrauliche Inhalte."),
                    13,MUTED).pack(fill="x",pady=d(5))
        row = self.row(card,35)
        if self.engine in (spec.PILOT, spec.FREEFALL) and self.local_planner:
            self.planner_row(row)
        else:
            self.connection_buttons = studio_choices.connection_row(self, row, direct=pilot)
        card = self.card(103,bottom=0,pad=17)
        row = self.row(card,41,7)
        ready = self.enabled or (pilot and not draft and not self.local_planner and not self.provider.get().strip())
        action_name = (tr("Als Entwurf") if draft else tr("Starten")) if ready else tr("Einrichten")
        self.action = Button(row,t,action_name,self.start,kind="primary",
                             icon=("mic" if draft else "start") if ready else "settings",height=41,size=14,width=149)
        self.action.pack(side="right")
        self.stop_button = Button(row,t,tr("Stopp"),self.stop,icon="stop",kind="danger",height=41)
        self.stop_button.pack(side="right",padx=d(10))
        if draft:
            t.label(row,tr("Lokales Diktat"),15,TEXT,True).pack(side="left")
            t.label(card,tr("Nur Text in Studio. Prüfe den Entwurf, bevor du die Aufgabe startest."),13,MUTED).pack(fill="x")
            return
        modes = [(value, tr(label)) for value, label in (NATIVE_MODES if native else MODES)]
        segments(row,t,modes,self.mode,lambda v:self.select("mode",v)).pack(side="left")
        label = {spec.DRY:tr("SkyUse zeigt den Plan und führt keine Eingaben aus."),
                 spec.LIVE:tr("Live erlaubt Maus- und Tastatureingaben nach deiner Freigabe."),
                 spec.GUIDE:tr("Der Client zeigt die Schritte an. Du bedienst die App selbst."),
                 spec.BACKGROUND:tr("Der Client darf in der angegebenen App im Hintergrund handeln.")}[self.mode]
        t.label(card,label,13,MUTED if self.mode in (spec.DRY,spec.GUIDE) else PINK).pack(fill="x")

    @staticmethod
    def traverse(widget, forward):
        (widget.tk_focusNext() if forward else widget.tk_focusPrev()).focus_set()
        return "break"

    def example(self):
        if self.job or not self.editor:
            return
        if self.editor.get("1.0","end-1c").strip() and not self.ask(tr("Auftrag ersetzen"), tr("Das Beispiel anstelle deines Auftrags einsetzen?")):
            return
        self.editor.delete("1.0","end")
        self.editor.insert("1.0", ("scroll down" if self.enabled else tr("Drücke „Tab“")) if self.engine == spec.PILOT else
                           tr("Zeige mir, wo ich die Ansicht vergrößern kann."))
        self.editor.focus_set()

    def pick_audio(self):
        if not self.job:
            path = filedialog.askopenfilename(parent=self.root,title=tr("WAV auswählen"),filetypes=[("WAV","*.wav")])
            if path:
                self.audio.set(path)
                self.render()

    def pick_window(self):
        self.run(["windows"],tr("Fenster ermitteln"),self.show_windows)

    def show_windows(self, payload):
        windows = payload.get("windows") or []
        if self.platform == "win32" and self.source == spec.TEXT:
            from skydive_pipeline.desktop_source import list_sources
            windows = [*windows, *list_sources()]
        if not windows:
            self.note(tr("Keine sichtbaren Fenster gefunden. Öffne zuerst die gewünschte App."),WARN)
            return
        Picker(self.root,self.t,windows,self.target.get("window"),self.region,self.bind_window,allow_whole=True)
        self.note(tr("Fensterliste geladen. Die Skizze verwendet nur Fenstermaße."))

    def bind_window(self, window, size, region):
        if window.get("kind") in ("desktop", "monitor"):
            self.review_in_live(selection=(window, size, region))
            return
        if self.target and window.get("window") != self.target.get("window"):
            self.success_label.set("")
        self.target, self.size, self.region = window,size,region
        self.activate.set(False)
        self.render()

    def review_in_live(self, *, selection=None):
        """Take only the selected surface and text. Start and permissions stay explicit."""
        if (self.job or self.page != "task" or self.engine != spec.PILOT or self.source != spec.TEXT
                or not self.editor or not spec.supports_pilot(self.platform)):
            return
        from skydive_pipeline.studio_live import live_request
        try:
            grant, text = live_request(self.editor.get("1.0","end-1c").strip())
        except ValueError as exc:
            self.note(str(exc), WARN)
            return
        if self.live.text.get().strip() and self.live.text.get() != text and not self.ask(
                tr("Auftrag ersetzen", "Replace request"),
                tr("Den Text in Live durch diese Aufgabe ersetzen?", "Replace the text in Live with this task?")):
            return
        self.live.reset()
        self.live.window, self.live.size, self.live.region = selection or (self.target, self.size, self.region)
        self.live.text.set(text)
        self.go("live", local_planner=self.preview_planner)
        if grant:
            self.live.permission(self.live.full)
        self.note(tr("Prüfe Ansicht und Zugriffsrechte, bevor du Live startest.",
                     "Review the view and permissions before starting Live."))
        self.live.entry.focus_set()

    def start(self):
        if self.job:
            return
        goal = self.editor.get("1.0","end-1c") if self.editor else ""
        if self.engine == spec.PILOT and self.source == spec.TEXT:
            from skydive_pipeline.live_scope import split_grant
            from skydive_pipeline.live_questions import is_question
            if split_grant(goal)[0] or (spec.supports_pilot(self.platform) and is_question(goal)):
                self.review_in_live()
                return
        if self.engine == spec.PILOT and self.source == spec.TEXT and not self.target:
            name = spec.application_search(goal)
            if name:
                if self.mode == spec.LIVE:
                    from skydive_pipeline.studio_live import offer_app
                    if offer_app(self, goal.strip(), lambda: self.editor.get("1.0", "end-1c").strip()):
                        return
                # Preview and ambiguous requests only prefill the local search.
                self.mode = spec.DRY
                self.activate.set(False)
                self.hosted.set(False)
                self.query.set(name)
                self.go("learn")
                return
        if not self.enabled and (self.engine != spec.PILOT or self.source != spec.TEXT or self.provider.get().strip()
                                 or self.local_planner):
            self.go("settings")
            return
        if (self.source != spec.TEXT and self.stt.get().strip() in spec.BUNDLED_STT
                and not self.companion.get("local_stt")):
            self.note(tr("Unter „Verbindung“ zuerst die lokale Sprache einrichten oder einen anderen Dienst wählen."),WARN)
            return
        try:
            if self.source != spec.TEXT and self.engine != spec.FREEFALL:
                plan = spec.dictation(self.source, self.audio.get(), self.stt.get().strip())
                if self.ask(tr("Lokales Diktat starten?"), plan.disclosure):
                    self.activate.set(False)
                    self.hosted.set(False)
                    self.mode = spec.DRY
                    self.run(plan.args,tr("Diktat mit Esc stoppen"),self.dictated)
                return
            from skydive_pipeline import provider_routes
            external = provider_routes.window_request(self, goal)
            target = None if external else studio_choices.task_planner(self)
            plan = spec.Task(engine=self.engine, mode=self.mode, source=self.source, text=goal,
                             audio=self.audio.get(), provider=target.provider if target else external or self.provider.get(),
                             decider="local" if target or external else self.decider.get(),
                             stt=self.stt.get(), window=self.target.get("window",""), app=self.target.get("app",""),
                             size=self.size, region=self.region, activate=self.activate.get(),
                             whole_window=bool(self.engine==spec.PILOT and self.size and tuple(self.region)==(0,0,*self.size)),
                             success_label=self.success_label.get(),
                             private=self.private.get(), allow_hosted=bool(external) or not target and self.hosted.get(),
                             pipewire=self.pipewire.get()).plan(enabled=self.enabled,platform=self.platform,
                                                                 bound=target)
        except ValueError as exc:
            self.note(str(exc),WARN)
            return
        mode = tr(dict(NATIVE_MODES+MODES)[self.mode])
        if external:
            plan = spec.Plan((*plan.args, "--studio-external"),
                             provider_routes.disclosure("window", external) + "\n\n" + plan.disclosure,
                             plan.interactive)
        if self.ask(tr("{} starten?", "Start {}?").format(mode), plan.disclosure):
            self.hosted.set(False)
            self.run(plan.args,mode,self.finished,interactive=plan.interactive)

    def dictated(self, result):
        text = result.get("text")
        if (result.get("applied") != 0 or not isinstance(text,str) or not text.strip()
                or not text.isprintable() or len(text) > 1024):
            self.note(tr(REASONS["dictation_empty"]), WARN)
            return
        self.source = spec.TEXT
        self.draft = (self.draft + "\n" if self.draft else "") + text
        self.render()
        self.editor.see("end")
        self.note(tr("Entwurf ergänzt. Prüfe den Text und starte die Aufgabe bei Bedarf separat."))

    def finished(self, result):
        if self.engine == spec.PILOT:
            self.note(*pilot_status(result,self.mode))
        else:
            self.note(tr("Sitzung beendet. Das Ergebnis findest du unter „Details“.") if self.platform != "win32"
                      or self.mode == spec.DRY and self.engine != spec.NATIVE else tr("Sitzung im Terminal beendet."))
        self.mode = spec.DRY
        self.activate.set(False)
        self.render()

    def index_summary(self):
        t,d = self.t,self.d
        card = self.index_card
        for child in card.winfo_children():
            child.destroy()
        row = self.row(card,37,5)
        t.label(row,tr("Lokaler App-Index"),17,bold=True).pack(side="left")
        if self.catalog.get("enabled"):
            Button(row,t,tr("Löschen"),self.clear,kind="danger",height=35).pack(side="right")
        Button(row,t,tr("Aktualisieren") if self.catalog.get("enabled") else tr("Apps erfassen"),self.scan,
               icon="add",height=35).pack(side="right",padx=d(10))
        row = self.row(card,46,6)
        updated = self.catalog.get("updated_at")
        date = tr("Noch nie")
        if updated:
            try:
                from datetime import datetime
                date = datetime.fromisoformat(str(updated).replace("Z","+00:00")).astimezone().strftime(tr("%d.%m.%Y  %H:%M Uhr"))
            except ValueError:
                date = shortened(str(updated),25)
        for key, value in ((tr("PROGRAMME"), self.catalog.get("apps","–")),
                           (tr("STARTBAR"), self.catalog.get("launchable","–")), (tr("ZULETZT AKTUALISIERT"),date)):
            col = tk.Frame(row,bg=CARD)
            col.pack(side="left",expand=True,fill="both")
            t.label(col,key,10,DIM,True).pack(fill="x")
            t.label(col,str(value),18,TEXT,True).pack(fill="x",pady=d(2))
        t.label(card,tr("Lokal gespeichert werden App-Einträge, Spitznamen und die Anzahl angeforderter Starts."),
                12,MUTED).pack(fill="x")

    def learn_page(self):
        t,d = self.t,self.d
        pilot = spec.supports_pilot(self.platform)
        self.index_card = self.card(146,pad=14)
        self.index_summary()
        card = self.card(374,bottom=0,pad=14)
        row = self.row(card,39,10)
        self.pager = tk.Frame(row,bg=CARD)
        self.previous = Button(self.pager,t,"‹",lambda:self.turn_page(-1),size=19,width=35,height=35)
        self.previous.pack(side="left")
        self.page_range = t.label(self.pager,"",12,MUTED,anchor="center")
        self.page_range.pack(side="left",padx=d(10))
        self.next_page = Button(self.pager,t,"›",lambda:self.turn_page(1),size=19,width=35,height=35)
        self.next_page.pack(side="left")
        self.action = Button(row,t,tr("Suchen"),self.find,icon="search",kind="primary")
        self.action.pack(side="right",padx=(d(10),0))
        entry = self.search_entry = t.entry(row,self.query,width=10)
        entry.pack(side="left",fill="both",expand=True)
        entry.bind("<Return>",lambda e:self.find())
        entry.bind("<Prior>",lambda e:self.turn_page(-1))
        entry.bind("<Next>",lambda e:self.turn_page(1))
        panel, self.tree = table(card,t,(("app",tr("Programm"),360,True),("score",tr("Treffer"),110,False),
                                          ("status",tr("Startbar"),130,False)),[])
        ttk.Style(self.root).configure("Catalog.Treeview",rowheight=d(22))
        self.tree.configure(style="Catalog.Treeview")
        panel.pack(fill="both",expand=True)
        self.tree.bind("<<TreeviewSelect>>",self.selection)
        action = self.choose_window if pilot else self.open_selected
        self.tree.bind("<Return>",action)
        self.tree.bind("<Double-Button-1>",action)
        self.empty_list = t.label(panel,size=14,color=MUTED,bg=FIELD,anchor="center",justify="center")
        row = self.row(card,46)
        self.window_btn = None
        if pilot:
            self.window_btn = Button(row,t,tr("Fenster wählen"),self.choose_window,icon="window",kind="primary")
            self.window_btn.pack(side="right",anchor="s",padx=(d(10),0))
            self.window_btn.set_enabled(False)
        self.open_btn = Button(row,t,tr("App öffnen"),self.open_selected,icon="arrow")
        self.open_btn.pack(side="right",anchor="s")
        self.open_btn.set_enabled(False)
        self.remember_btn = Button(row,t,tr("Spitznamen"),self.remember,kind="link")
        self.remember_btn.pack(side="right",anchor="s",padx=d(10))
        self.remember_btn.set_enabled(False)
        self.pick_after_open = tk.BooleanVar(self.root,False)
        if pilot:
            t.check(row,tr("Nach Start Fenster wählen"),self.pick_after_open).pack(side="left",pady=(d(8),0))
        else:
            t.label(row,tr("Start erst nach deiner Bestätigung."),12,MUTED).pack(side="left",pady=(d(8),0))
        self.show_entries(self.found,self.search_term)
        entry.focus_set()

    def show_entries(self, rows, term, message=""):
        # Keep the Entry (including its caret and selection) and the table alive.
        self.found, self.search_term = rows, term
        self.tree.delete(*self.tree.get_children())
        self.tree.focus("")
        self.selection()
        self.tree.configure(displaycolumns=("app","score","status") if term else ("app","status"))
        for i,row in enumerate(rows):
            self.tree.insert("","end",iid=str(i),values=(row["name"],row.get("score",""),
                             tr("Ja") if row.get("launchable") is True else tr("Nur Anzeige")))
        self.tree.yview_moveto(0)
        if rows:
            self.empty_list.place_forget()
        else:
            if not message:
                message = (tr("Noch keine Apps erfasst.\nStarte mit „Apps erfassen“.") if not self.catalog.get("enabled")
                           else tr("Keine passenden Apps gefunden.") if term else tr("Keine Apps im lokalen Verzeichnis."))
            self.empty_list.config(text=message)
            self.empty_list.place(x=0,y=0,relwidth=1,relheight=1)
        count = self.catalog.get("apps",0)
        self.previous.set_enabled(bool(rows) and not term and self.catalog_offset>0)
        self.next_page.set_enabled(bool(rows) and not term and self.catalog.get("more",False))
        if not term and count>PAGE_SIZE:
            start = self.catalog_offset
            caption = tr("{0}–{1} von {2}", "{0}–{1} of {2}").format(start + 1, start + len(rows), count) if rows else "…"
            self.page_range.configure(text=caption)
            self.pager.pack(side="right",before=self.action,padx=(self.d(14),0))
        else:
            self.pager.pack_forget()

    def catalog_result(self, data):
        if self.page!="learn" or not isinstance(data.get("enabled"),bool):
            return
        summary = ("apps","launchable","updated_at","enabled")
        changed = any(self.catalog.get(key)!=data.get(key) for key in summary)
        self.catalog = data
        if changed:
            self.index_summary()
        if "matches" not in data:  # Completed scan or clear, never a search result.
            self.cancel_search()
            self.catalog_offset = 0
            if data["enabled"]:
                self.refresh_catalog()
                return
        rows = data.get("matches",[])
        term = self.query.get().strip()
        if not term and not rows and self.catalog_offset:
            # Another client may have removed the last page since the previous read.
            self.catalog_offset = 0
            self.refresh_catalog()
            return
        self.show_entries(rows,term)
        if data.get("warnings"):
            self.note(tr("Einige Quellen waren nicht verfügbar. Aktualisiere bei Bedarf den App-Index."),WARN)
        elif not data["enabled"]:
            self.note(tr("Der lokale Index ist leer."))
        elif term:
            self.note(tr("{} Treffer im lokalen Verzeichnis.", "{} matches in the local index.").format(len(rows)) if len(rows)<PAGE_SIZE else
                      tr("Die ersten 10 Treffer. Verfeinere bei Bedarf die Suche."))
        else:
            self.note(tr("Gib einen App-Namen oder Spitznamen ein, um die Liste zu filtern."))

    def scan(self):
        if not self.job and self.ask(tr("Apps erfassen?"),
                tr("SkyUse speichert Einträge installierter Programme lokal. Spitznamen und die Anzahl "
                "angeforderter Starts helfen bei der Suche. Der Vorgang aktualisiert den Index und öffnet keine App.")):
            self.query.set("")
            self.run(["learn","scan"],tr("Programme erfassen"),self.catalog_result)

    def clear(self):
        if not self.job and self.ask(tr("Lokalen Index löschen?"),
                tr("Alle erfassten Einträge, Spitznamen und Zähler werden aus dem SkyUse-Verzeichnis entfernt. "
                "Die installierten Programme bleiben erhalten.")):
            self.query.set("")
            self.run(["learn","clear","--confirm"],tr("Verzeichnis löschen"),self.catalog_result)

    def cancel_search(self):
        if self.search_after is not None:
            self.root.after_cancel(self.search_after)
            self.search_after = None
        if self.search_read is not None:
            self.search_read.cancel()
            self.search_read = None

    def dispose_search(self, event):
        if event.widget is self.root:
            self.clear_scan()
            self.cancel_search()
            if self.search_pool:
                self.search_pool.shutdown(wait=False,cancel_futures=True)

    def refresh_catalog(self):
        """Read the current query or page locally, also after editing an alias."""
        self.cancel_search()
        if self.page!="learn" or self.closing:
            return
        if self.job:
            self.search_after = self.root.after(70,self.refresh_catalog)
            return
        term = self.query.get().strip()
        self.show_entries([],term,tr("Lokalen Index lesen …"))
        if self.search_pool is None:
            self.search_pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix="studio-index")
        if term:
            self.catalog_offset = 0
            read = self.search_pool.submit(learning.find,term,limit=PAGE_SIZE)
        else:
            read = self.search_pool.submit(learning.browse,offset=self.catalog_offset,limit=PAGE_SIZE)
        self.search_read = read

        def display():
            # Only Tk consumes a result. An older search may finish after a new keystroke.
            if self.search_read is not read:
                return
            if not read.done():
                self.search_after = self.root.after(8,display)
                return
            self.search_after = self.search_read = None
            if self.page!="learn" or self.closing or self.query.get().strip()!=term:
                return
            try:
                data = read.result()
            except (OSError,ValueError,RuntimeError,KeyError):
                message = (tr("Bitte einen kurzen App-Namen ohne Pfad eingeben.") if term else
                           tr("Der lokale Index konnte nicht gelesen werden."))
                self.show_entries([],term,message)
                self.note(message,WARN)
                return
            self.catalog_result(data)
        self.search_after = self.root.after(8,display)

    def find(self):
        if not self.job:
            self.refresh_catalog()
        return "break"

    def turn_page(self, direction):
        button = self.previous if direction<0 else self.next_page
        if button.enabled and not self.job and not self.query.get().strip():
            self.catalog_offset = max(0,self.catalog_offset+direction*PAGE_SIZE)
            self.refresh_catalog()
        return "break"

    def invalidate(self, *_):
        if self.page=="learn" and not self.closing:
            self.cancel_search()
            self.catalog_offset = 0
            self.show_entries([],self.query.get().strip(),tr("Lokalen Index lesen …"))
            self.search_after = self.root.after(70,self.refresh_catalog)

    def current_app(self):
        if self.found and self.query.get().strip() == self.search_term and self.tree.selection():
            return self.found[int(self.tree.selection()[0])]
        return {}

    def selection(self, *_):
        item = self.current_app()
        self.open_btn.set_enabled(item.get("launchable") is True)
        self.remember_btn.set_enabled(bool(item))
        if self.window_btn:
            self.window_btn.set_enabled(bool(item))

    def choose_window(self, event=None, *, launched=None):
        if self.job or self.page != "learn" or not spec.supports_pilot(self.platform):
            return "break"
        if event is not None and getattr(event,"num",None) == 1:
            if self.tree.identify_row(event.y) not in self.tree.selection():
                return "break"
        row = self.current_app()
        try:
            item = spec.item_id(row)
        except ValueError as exc:
            self.note(str(exc),WARN)
            return "break"
        name = shortened(str(row.get("name") or "App"),28)

        def current():
            return self.page == "learn" and self.current_app().get("id") == item

        def all_windows():
            if current():
                self.run(["windows"],tr("Sichtbare Fenster ermitteln"),lambda data:display(data,False))

        def adopt(window, size, region):
            if not current():
                return
            # Keep the text draft, never carry permissions or a previous goal
            # into an independently selected app and region.
            self.mode, self.source, self.engine = spec.DRY, spec.TEXT, spec.PILOT
            self.success_label.set("")
            self.hosted.set(False)
            self.page = "task"
            self.bind_window(window,size,region)
            self.note(tr("Ausschnitt übernommen. Prüfe deinen Auftrag vor dem Trockenlauf."))

        def display(payload, filtered=True):
            if not current():
                self.note(tr("Die Auswahl wurde geändert. Wähle das gewünschte Fenster erneut."),WARN)
                return
            windows = payload.get("windows") or []
            if filtered and (not windows or payload.get("matched_by") != "local_app_index"):
                message = {
                    "ambiguous": tr("Mehrere Programme teilen sich dieselbe Fensterkennung."),
                    "no_binding": tr("Die App hat keine eindeutige Fensterkennung."),
                    "index_changed": tr("Der Eintrag hat sich geändert. Aktualisiere bei Bedarf den Index."),
                }.get(payload.get("reason"),tr("Kein passendes Fenster ist sichtbar."))
                self.note(message,WARN)
                if self.ask(tr("Fenster manuell wählen?"),tr("„{0}“\n\n{1}\n\nAlle sichtbaren Fenster ohne Titel anzeigen? Dabei wird keine App gestartet.", "“{0}”\n\n{1}\n\nShow all visible windows without their titles? No app will open.").format(name, message)):
                    all_windows()
                return
            if not windows:
                self.note(tr("Kein Fenster sichtbar. Öffne zuerst die gewünschte App und wähle ihr Fenster."),WARN)
                return
            Picker(self.root,self.t,windows,None,(),adopt,app_name=name if filtered else "",
                   show_all=all_windows if filtered else None)
            self.note(tr("Wähle ein Fenster und bestätige den Ausschnitt für deine Aufgabe."))

        if launched is None:
            self.run(["windows","--app-id",item],tr("Passende Fenster ermitteln"),display)
        elif (launched.get("id") != item or launched.get("launched") is not True
              or launched.get("window_state") not in ("visible","multiple") or not launched.get("windows")
              or launched.get("matched_by") != "local_app_index" or launched.get("error")):
            self.note(tr("Start angefordert. Prüfe mit „Fenster wählen“, ob die App inzwischen sichtbar ist."),WARN)
        else:
            display(launched)
        return "break"

    def remember(self):
        row = self.current_app()
        if self.job or not row:
            return
        try:
            Nicknames(self.root, self.t, row, self.refresh_catalog)
        except (OSError, KeyError, RuntimeError, ValueError):
            self.note(tr("Die App ist nicht mehr verfügbar. Aktualisiere das lokale Verzeichnis."), WARN)

    def open_selected(self, *_):
        if self.job:
            return "break"
        row = self.current_app()
        try:
            args = spec.open_action(row)
        except ValueError as exc:
            self.note(str(exc),WARN)
            return "break"
        name = " ".join(str(row.get("name","App")).split())
        pick = self.pick_after_open.get() and spec.supports_pilot(self.platform)
        extra = tr("\nAnschließend passende Fenster zur Auswahl anzeigen.") if pick else ""
        if not self.ask(tr("App öffnen?"),tr("„{0}“ jetzt auf diesem Gerät starten?{1}\n\nLokale ID\n{2}", "Launch “{0}” on this device now?{1}\n\nLocal ID\n{2}").format(name, extra, row["id"])):
            return "break"
        if self.current_app().get("id") != row["id"]:
            self.note(tr("Die Auswahl wurde geändert. Die App wurde nicht gestartet."),WARN)
            return "break"
        if pick:
            args += ["--wait-window-ms","2000"]
        def opened(data):
            if data.get("launched") is not True:
                self.note(tr("Die App wurde nicht geöffnet."),WARN)
            elif not pick:
                self.note(tr("Programmstart angefordert."))
            elif self.current_app().get("id") != row["id"]:
                self.note(tr("Start angefordert. Auswahl geändert. Prüfe das Fenster separat."),WARN)
            else:
                self.choose_window(launched=data)
        self.run(args,tr("Programm starten"),opened)
        return "break"

    def clear_scan(self):
        if getattr(self, "_local_scan", None) is not None:
            from skydive_pipeline.studio_discovery import cancel_scan
            cancel_scan(self)

    def auto_setup(self):
        if not self.job:
            from skydive_pipeline import studio_discovery
            studio_discovery.open_dialog(self)

    def choose_rules(self, value):
        if self.job or self.local_planner or value not in ("skyuse", "local"):
            return
        if self.provider.get().strip():
            self.decider.set(value)
        elif not studio_choices.save_planner(self, self.paused_planner, direct=value):
            return
        self.render()

    def direct(self):
        if self.job:
            return
        check = "skyuse" if self.decider.get() == "skyuse" else "local"
        if studio_choices.save_planner(self, self.saved_planner or self.paused_planner, direct=check):
            if spec.supports_pilot(self.platform):
                self.engine = spec.PILOT
            self.render()

    def choose_planner(self):
        if self.job:
            return
        if self.paused_planner and not self.provider.get().strip():
            if self.planner_recheck or self.planner_missing:
                from skydive_pipeline.studio_local_endpoint import Target
                if type(self.paused_planner) is Target:
                    self.local_server()
                else:
                    self.auto_setup()
                return
            if self.use_planner(self.paused_planner):
                return
        self.auto_setup()

    def toggle_connection(self):
        if not self.job:
            self.connection_expanded = not self.connection_expanded
            self.render()
            self.more_button.focus_set()

    def add_decision(self):
        if not self.job:
            from skydive_pipeline.studio_decision import open_dialog
            open_dialog(self)

    def settings_page(self):
        from skydive_pipeline import studio_agents, studio_discovery
        if self.auto_status:
            studio_discovery.start_scan(self)
        t,d = self.t,self.d
        self.agent_button = Button(self.state.master, t, tr("Agent verbinden", "Connect an agent"),
                                   lambda: studio_agents.AgentDialog(self), icon="add", height=34)
        self.agent_button.pack(side="right", anchor="n", padx=d(14), pady=d(4))
        card = self.card(104,pad=15)
        row = self.row(card,37,5)
        t.label(row,tr("Auf diesem Computer", "On this computer"),17,bold=True).pack(side="left")
        self.find_button = Button(row,t,tr("Automatisch einrichten","Automatic setup"),self.auto_setup,
                                  icon="search",kind="primary",height=36)
        self.find_button.pack(side="right")
        if self.enabled and self.platform == "win32":
            from skydive_pipeline import studio_providers
            self.provider_button = Button(row,t,tr("KI-Anbieter","AI providers"),
                                          lambda:studio_providers.open_dialog(self), height=35)
            self.provider_button.pack(side="right",padx=d(8))
        if not self.enabled:
            Button(row,t,tr("Freefall einrichten", "Set up Freefall"),self.install,
                   icon="add",height=35).pack(side="right",padx=d(8))
        value = (tr("Freefall ist installiert. SkyUse sucht lokale Modelle und Sprachpakete.",
                    "Freefall is installed. SkyUse looks for local models and speech packs.")
                 if self.enabled else tr("Direktbefehle funktionieren sofort. Für Sprache und KI richte Freefall ein.",
                                         "Direct commands work now. Set up Freefall to use speech and AI."))
        t.label(card,value,13,TEXT).pack(fill="x",pady=(d(2),d(4)))
        has_detail = bool(self.local_planner or self.planner_invalid or self.paused_planner or self.hosted.get())
        card = self.card(254 if self.connection_expanded else 208 if has_detail else 184, pad=15)
        row = self.row(card,34,6)
        t.label(row,tr("Wie SkyUse arbeitet", "How SkyUse works"),17,bold=True).pack(side="left")
        caret = "▾  " if self.connection_expanded else "▸  "
        self.more_button = Button(row,t,caret + tr("Erweitert", "Advanced"),self.toggle_connection,
                                  kind="link",height=32)
        self.more_button.pack(side="right")
        self.decision_add = Button(row,t,tr("Entscheidungsmodell hinzufügen","Add decision model"),self.add_decision,
                                   icon="add",height=33)
        self.decision_add.pack(side="right",padx=d(10))
        row = self.row(card,38,5)
        t.label(row,tr("Aufträge", "Requests"),13,MUTED,width=14).pack(side="left")
        planned = bool(self.local_planner or self.provider.get().strip() or self.planner_invalid)
        self.direct_button = Button(row,t,tr("Direktbefehle", "Direct commands"),self.direct,
                                    kind="segment",active=not planned,height=35)
        self.direct_button.pack(side="left",padx=(0,d(8)))
        plan = tr("Mit Planer", "Use planner") if self.paused_planner else tr("KI auswählen", "Choose AI")
        self.plan_button = Button(row,t,plan,self.choose_planner,
                                  kind="segment",active=planned,height=35)
        self.plan_button.pack(side="left")
        hint = (studio_choices.model_name(self.provider.get().strip()) if self.provider.get().strip()
                else tr("Ohne Planer", "No planner"))
        self.planner_label = t.label(row,hint,12,BLUE)
        self.planner_label.pack(side="left",padx=(d(12),0))
        row = self.row(card,38,4)
        t.label(row,tr("Prüfung", "Checks"),13,MUTED,width=14).pack(side="left")
        self.rules_button = Button(row,t,studio_choices.check_name("local"),lambda:self.choose_rules("local"),
                                   kind="segment",active=self.decider.get()=="local",height=35)
        self.rules_button.pack(side="left",padx=(0,d(8)))
        self.model_button = Button(row,t,studio_choices.check_name("skyuse"),lambda:self.choose_rules("skyuse"),
                                   kind="segment",active=self.decider.get()=="skyuse",height=35)
        self.model_button.pack(side="left")
        self.decision_refresh = Button(row,t,tr("Status prüfen"),self.refresh,kind="link",height=34)
        self.decision_refresh.pack(side="right")
        self.decision_label = t.label(card,"",12,MUTED)
        self.decision_label.pack(fill="x",pady=(d(2),d(4)))
        if self.local_planner or self.planner_invalid:
            self.planner_detail = t.label(card,"",13,MUTED)
            self.planner_detail.pack(fill="x")
            self.planner_status()
        elif self.paused_planner and not self.provider.get().strip():
            t.label(card,tr("Planer pausiert", "Planner paused") + "    " +
                    studio_choices.model_name(self.paused_planner.provider),13,MUTED).pack(fill="x")
        elif spec.supports_pilot(self.platform) and (self.connection_expanded or self.hosted.get()):
            t.check(card,tr("Für die nächste Fensteraufgabe externe Dienste erlauben",
                            "Allow external services for the next window task"),self.hosted).pack(anchor="w")
        if self.connection_expanded:
            row = self.row(card,36)
            self.server_button = Button(row,t,tr("Server prüfen", "Check server"),self.local_server,
                                        kind="link",height=32)
            self.server_button.pack(side="left")
            self.server_button.set_enabled(self.enabled)
            Button(row,t,tr("Eigene Modellkennungen", "Custom model IDs"),lambda: studio_choices.advanced(self),
                   kind="link",height=32).pack(side="left",padx=d(8))
            Button(row,t,tr("Standardwerte"),self.defaults,kind="link",height=32).pack(side="right")
        card = self.card(151,bottom=0,pad=15)
        row = self.row(card,36,6)
        t.label(row,tr("Sprache und Stimme", "Speech and voice"),17,bold=True).pack(side="left")
        Button(row,t,tr("Stimme einstellen", "Voice settings"),self.live.voice_settings,
               kind="link",height=34).pack(side="right")
        self.speech_picker = Button(row,t,studio_choices.speech_name(self.stt.get()),
                                    lambda: studio_choices.change_speech(self),height=34)
        self.speech_picker.pack(side="right",padx=d(10))
        row = self.row(card,39,7)
        self.action = Button(row,t,tr("Nur Stimme","Voice only") if self.voice_only else tr("Zur Aufgabe"),
                             lambda:self.go("listen" if self.voice_only else "task"),kind="primary",icon="arrow")
        self.action.pack(side="right")
        if spec.supports_pilot(self.platform):
            Button(row,t,tr("Zu Live", "Open Live"),lambda:self.go("live"),height=37).pack(side="right",padx=d(9))
        local_stt = self.companion.get("local_stt") is True
        audio = Button(row,t,tr("Sprachmodell laden") if local_stt else tr("Lokale Sprache einrichten"),
                       self.install_speech if self.enabled else lambda: self.install(local=True),icon="mic",height=37)
        audio.pack(side="left")
        if self.platform == "darwin":
            app = Button(row,t,tr("Mac-App öffnen") if self.mac.get("built_for_current_sources") else tr("Mac-App bauen"),
                         self.mac_action,height=36,kind="link")
            app.pack(side="left",padx=d(4))
            app.set_enabled(self.enabled and self.mac.get("macos_14_or_later") is True)
        t.label(card,tr("Das Mikrofon bleibt aus, bis du es für einen Auftrag oder Live freigibst.",
                        "The microphone stays off until you enable it for a task or Live."),12,MUTED).pack(fill="x")

    @staticmethod
    def discover_protected_local():
        from skydive_pipeline.protected_planner import discover
        return discover()

    def verify_protected_local(self, target):
        from skydive_pipeline.studio_protected import open_dialog
        open_dialog(self, target)

    def use_planner(self, target, page=None):
        if (self.job or not self.enabled or self.closing or page not in (None, "live", "task")
                or not spec.supports_pilot(self.platform)):
            return False
        if page is None:
            if not target or not studio_choices.save_planner(self, target):
                return False
            self.render()
            self.note(tr("Planer für Fenster, Freefall und Live gespeichert.",
                         "Planner saved for Window, Freefall and Live."), GREEN)
            return True
        self.hosted.set(False)
        self.live.reset()
        self.activate.set(False)
        self.mode = spec.DRY
        if page == "task":
            self.engine, self.source = spec.PILOT, spec.TEXT
        self.go(page, local_planner=target)
        self.note(tr("Nur für den nächsten Start. Danach gilt wieder deine bisherige Verbindung.",
                     "Only for the next launch. Your previous connection will be restored afterwards."))

    def planner_status(self):
        if not self.local_planner and not self.planner_invalid:
            return
        tag, color = studio_choices.planner_hint(self)
        target = self.local_planner
        name = studio_choices.model_name(target.provider) if target else ""
        if self.page == "settings":
            self.planner_label.configure(text=tag + ("    " + name if name else ""), fg=color)
            detail = getattr(self, "planner_detail", None)
            if detail and detail.winfo_exists():
                detail.configure(text=studio_choices.planner_error() if color == WARN else target.url, fg=color)
        elif self.page in ("task", "live") and getattr(self, "planner_label", None) and self.planner_label.winfo_exists():
            self.planner_label.configure(text=f"{tag}    {name}\n{target.url}", fg=color)

    def planner_row(self, row):
        label = tr("Zurücksetzen", "Reset") if self.preview_planner else tr("Verbindung")
        command = self.clear_planner if self.preview_planner else lambda: self.go("settings")
        self.planner_reset = Button(row, self.t, label, command,
                                    height=30, kind="link")
        self.planner_reset.pack(side="right")
        self.planner_label = self.t.label(row, "", 13, BLUE)
        self.planner_label.pack(side="left", fill="x", expand=True)
        self.planner_status()
        return self.planner_reset

    def clear_planner(self):
        if self.job or not self.preview_planner:
            return
        self.preview_planner = None
        self.mode = spec.DRY
        self.hosted.set(False)
        self.activate.set(False)
        self.live.reset()
        self.render()
        self.note(tr("Bisherige Verbindung wiederhergestellt.", "Previous connection restored."))

    def local_server(self):
        if self.job or not self.enabled or self.closing:
            return
        if self.server_dialog:
            self.server_dialog.lift()
            return
        from skydive_pipeline.studio_local_model import LocalModelDialog
        self.server_dialog = LocalModelDialog(self)

    def defaults(self):
        if not self.job and studio_choices.save_planner(self, None):
            studio_choices.select_speech(self, "")
            self.render()

    def decision_view(self):
        info = self.companion.get("decision") or {}
        checking = self.job is not None and self.operation == "companion"
        ready = self.enabled and info.get("state") in ("ready", "configured")
        self.rules_button.set_enabled(not self.job and not self.local_planner)
        self.model_button.set_enabled(ready and not self.job and not self.local_planner)
        color = GREEN if ready and info["state"] == "ready" else MUTED
        if not ready and self.decider.get() == "skyuse":
            color = WARN
        message = decision_note({"state":"checking"} if checking else info)
        if info.get("state") in ("configured","ready") and not checking:
            try:
                from skydive_pipeline.decision_setup import current, published
                saved = published() if info["state"] == "ready" else current()[1]
                if saved:
                    if saved == getattr(self, "checked_decision", None):
                        message = tr("Text", "Text") + "  2/2  " + tr("Bestanden", "Passed")
                        color = GREEN
                    message = shortened(saved.model, 30) + "    " + message
            except (OSError, ValueError, RecursionError):
                pass
        self.decision_label.configure(text=message, fg=MUTED if checking else color)

    def refresh(self):
        if self.job or self.closing:
            return
        args = ["companion","status"]
        if self.page == "settings":
            # A failed or cancelled refresh cannot leave an old lease selectable.
            self.companion.pop("decision", None)
            self.decision_view()
            args.append("--decision")
        self.run(args,tr("Installation prüfen"),self.config_result)

    def config_result(self, data):
        self.companion = data
        self.render()
        self.note(self.idle_note() if self.enabled or self.page == "listen" else
                  tr("Freefall unter „Verbindung“ einrichten. Die lokale App-Suche ist bereits verfügbar."))
        if self.page == "settings" and self.platform == "darwin" and self.enabled:
            def check_mac(payload):
                self.mac = payload
                self.render()
                self.note(tr("Menüleisten-App geprüft. Öffne sie für die native Steuerung ab macOS 14."))
            self.run(["app","status"],tr("Mac-App prüfen"),check_mac)
        # The automatic Mac app check is part of this installation check.
        self.installation_checked = True

    def install(self, local=False):
        if self.job:
            return
        message = (tr("Die lokale Spracherweiterung benötigt Python 3.12 oder 3.13. ") if local else "")
        message += (tr("SkyUse lädt Python-Pakete aus dem Internet, richtet Freefall ein und aktiviert "
                    "die zugehörigen Werkzeuge für neue Sitzungen. Es wird kein Modell gestartet."))
        if self.ask(tr("Erweiterung installieren?"),message):
            def installed(_):
                self.clear_scan()
                self.refresh()
            self.run(["companion","install"]+(["--local-stt"] if local else []),
                     tr("Erweiterung installieren"),installed)

    def install_speech(self):
        if self.job or not self.enabled:
            return
        if not self.companion.get("local_stt"):
            self.install(True)
            return
        stt = self.stt.get().strip()
        if stt not in spec.BUNDLED_STT:
            self.note(tr("Wähle unter Verbindung ein installiertes Sprachmodell.",
                         "Choose an installed speech model in Connection."), WARN)
        elif self.ask(tr("Sprachmodell laden?"),tr("„{}“ aus dem Internet auf dieses Gerät herunterladen?", "Download “{}” from the internet to this device?").format(studio_choices.speech_name(stt))):
            def installed(_):
                self.clear_scan()
                self.render()
                self.note(tr("Sprachmodell installiert."))
            self.run(["freefall","speech-model","install",stt],tr("Sprachmodell laden"),installed)

    def mac_action(self):
        if self.job or not self.enabled:
            return
        if self.mac.get("built_for_current_sources"):
            if self.ask(tr("Mac-App öffnen?"), tr("Die Menüleisten-App läuft eigenständig und verwaltet ihre Freigaben selbst. "
                        "Beende sie über das Menüleistensymbol.")):
                self.run(["app","open"],tr("Mac-App öffnen"),lambda _:self.note(tr("Die Mac-App läuft eigenständig.")))
        elif self.ask(tr("Mac-App bauen?"), tr("Den mitgelieferten Quellcode mit Swift 6 und den Apple-Entwicklertools "
                      "auf diesem Mac bauen?")):
            self.run(["app","build"],tr("Mac-App bauen"),lambda _:self.refresh())

    def ask(self, title, text):
        return messagebox.askyesno(title, text, parent=self.root, default="no", icon="question")

    def run(self, args, label, callback, *, interactive=False):
        if self.job or self.closing:
            return
        try:
            bound = studio_choices.launch_planner(self, args)
            opts = {"local_planner":bound} if bound else {}
            self.job = self.runner(args,interactive=interactive,**opts)
        except (ValueError,OSError) as exc:
            self.note(safe_log(str(exc)),WARN)
            return
        self.callback, self.label = callback, label
        self.operation = "speech-model" if tuple(args[:2]) == ("freefall", "speech-model") else args[0]
        self.installation_checked = False
        self.parts, self.log = {"out":"","err":""}, ""
        self.set_busy(True)
        message = label+" …"
        if self.job.terminal:
            message = label+tr(". Freigaben im Terminal. Im Studio stoppt Esc, im Ziel zweimal Esc.")
        elif args[0] in ("pilot", "live", "listen"):
            message = label+tr(". Esc stoppt die Sitzung.")
        elif interactive:
            message = label+tr(". Im Studio mit Esc stoppen.")
        self.note(message)
        self.root.after(40,self.poll)

    def poll(self):
        for _ in range(32):
            try:
                kind, chunk = self.job.events.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                self.done(chunk)
                return
            if self.operation in ("listen", "live"):
                # Speech can span several pipe reads. Never put either pipe in
                # command buffers, diagnostics, logs or error reports.
                if kind == "out":
                    (self.listener if self.operation == "listen" else self.live).receive(chunk)
                continue
            self.parts[kind] = (self.parts[kind]+chunk)[-1_000_000:]
            if self.operation != "dictate":
                self.log = safe_log(self.log+chunk)
            if self.job.tty is not None and not self.job.stopping:
                self.prompt(self.parts[kind].rstrip())
        self.root.after(45,self.poll)

    def prompt(self, output):
        # The child reads from a real pty. No pre-filled answers, bypass flags or replay.
        if output.endswith("Type 'live' to continue:"):
            token, yes = "live","live"
        elif output.endswith("Run it? [y/N]"):
            token, yes = tr("ja","yes"),"y"
        elif output.endswith("Press Enter to accept, or type n and Enter to stop:"):
            token, yes = tr("ja","yes"),""
        else:
            return
        reply = simpledialog.askstring(tr("Freigabe im Terminal"),
            safe_log(output)[-850:]+tr("\n\nFür diese Freigabe „{}“ eingeben. Abbrechen lehnt ab.", "\n\nType “{}” to approve. Cancel to decline.").format(token),
            parent=self.root)
        try:
            self.job.answer(yes if reply == token else "n")
        except OSError:
            self.stop()

    def done(self, code):
        stopped, self.job = self.job.stopping, None
        parts, self.parts = self.parts, {}
        if self.local_planner and self.operation in ("pilot", "live", "freefall"):
            self.preview_planner = None
            if self.operation in ("pilot", "freefall"):
                self.mode = spec.DRY
                self.activate.set(False)
                self.render()
        self.set_busy(False)
        if self.closing:
            self.root.destroy()
            return
        raw = parts["out"].strip()
        try:
            data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            try:
                data = json.loads(raw.splitlines()[-1])
            except json.JSONDecodeError:
                data = {}
        payload = data if isinstance(data,dict) else {}
        if self.operation == "live":
            payload = self.live.result
            self.live.ended(payload)
            if stopped:
                self.live.finished(dict(payload, reason="user_stop"))
                return
        elif self.operation == "listen":
            payload = self.listener.result
            self.listener.ended(payload)
            if stopped:
                self.listener.finished(payload)
            elif code or payload.get("outcome") != "stopped":
                message = payload.get("reason")
                if message in ("dictation_model", "dictation_microphone", "dictation_failed", "companion_required"):
                    self.note(tr(REASONS.get(message, REASONS["dictation_model"])),WARN)
                elif message == "microphone_busy":
                    self.note(tr("Ein anderes SkyUse-Fenster hört bereits zu.", "Another SkyUse window is listening."),WARN)
                elif message in ("wake_profile_unavailable", "speech_unavailable"):
                    from skydive_pipeline.studio_live import feedback
                    self.note(feedback(payload),WARN)
                else:
                    self.note(tr("Spracheingabe beendet. Prüfe Gerät und Sitzung.",
                                 "Listening ended. Check your device and session."),WARN)
            else:
                self.callback(payload)
            return
        if (not stopped and self.operation == "pilot"
                and (payload.get("outcome") == "unverified" or payload.get("effect_unknown") is True)):
            self.callback(payload)
            return
        if self.page == "task" and (stopped or code):
            self.mode = spec.DRY
            self.activate.set(False)
            self.render()
        if stopped:
            self.note(tr("Vorgang gestoppt. Überprüfe vor dem Fortsetzen den aktuellen Zustand."),WARN)
            return
        if code:
            if self.operation == "dictate":
                reason = payload.get("error")
                if not isinstance(reason,str) or not reason.startswith("dictation_"):
                    reason = "dictation_failed"
                self.note(tr(REASONS.get(reason,REASONS["dictation_failed"])), WARN)
                return
            lines = (parts["err"].strip() or raw).splitlines()
            message = lines[-1] if lines else tr("{0} mit Rückgabecode {1} beendet", "{0} ended with exit code {1}").format(self.label,code)
            try:
                item = json.loads(message)
                if isinstance(item,dict):
                    message = str(item.get("reason") or item.get("error") or message)
            except json.JSONDecodeError:
                pass
            if self.operation == "windows" and payload.get("error"):
                message = str(payload["error"])
            if self.operation in ("pilot", "live") and payload.get("reason"):
                message = str(payload["reason"])
            if self.operation in ("pilot", "live") and message in ("local_decision_required", "local_decision_changed"):
                self.companion.pop("decision", None)
                if payload.get("effect_unknown") or payload.get("check_effect_before_retry"):
                    hint = tr("Modellverbindung verloren. Prüfe vor dem Fortsetzen die letzte Aktion.",
                              "Model connection lost. Check the last action before continuing.")
                elif message == "local_decision_changed":
                    hint = tr("Die Modellverbindung hat sich geändert. Prüfe deine Auswahl.",
                              "The model connection changed. Check your selection.")
                else:
                    hint = tr("Die Modellprüfung ist nicht verfügbar. Prüfe die Verbindung.",
                              "Model checks are unavailable. Check your connection.")
                self.note(hint, WARN)
                self.reconnect.pack(side="right", before=self.status)
                return
            if message == "local_profile_changed":
                self.note(tr("Lokale Verbindung geändert. Prüfe den Server vor dem nächsten Start.",
                             "Local connection changed. Check the server again before starting."), WARN)
                return
            if self.operation == "live" and message not in REASONS:
                from skydive_pipeline.studio_live import feedback
                if message in ("wake_profile_unavailable", "speech_unavailable"):
                    self.note(feedback(payload),WARN)
                    return
                reason = {
                    "microphone_busy": tr("Ein anderes SkyUse-Fenster hört bereits zu.", "Another SkyUse window is listening."),
                    "local_vision_required": tr("Für die Bildanalyse ist ein lokaler Bilddienst erforderlich.",
                                                "Image analysis requires a local vision service."),
                    "local_vision_unavailable": tr("Lokaler Bilddienst nicht erreichbar. Prüfe die Verbindung.",
                                                   "Local vision service unavailable. Check Connection."),
                    "check_effect_before_retry": tr("Prüfe das Ergebnis vor dem nächsten Versuch.",
                                                    "Check the result before retrying."),
                    "keyboard_focus_unavailable": tr("Tastaturziel nicht prüfbar. Eingaben gestoppt.",
                                                      "Keyboard target unclear. Input stopped."),
                    "desktop_unavailable": tr("Desktop nicht verfügbar. Prüfe die Sitzung.",
                                               "Desktop unavailable. Check the session."),
                }
                self.note(reason.get(message, tr("Live unterbrochen. Prüfe Fenster und Verbindung unter „Details“.",
                                                 "Live interrupted. Check the window and connection in Details.")), WARN)
                return
            self.note(tr(REASONS[message]) if message in REASONS else safe_log(message),WARN)
            return
        self.callback(payload)

    def show_diagnostics(self, parent):
        from skydive_pipeline import live_diagnostics

        title = tr("Live-Diagnose", "Live diagnostics")
        d = self.d
        restore_grab = parent.grab_current() is parent
        top = modal(parent, title)
        if not restore_grab:
            # Leave Stop accessible while a command is running.
            top.grab_release()
        else:
            def restore(event):
                if event.widget is top and parent.winfo_exists():
                    parent.grab_set()
            top.bind("<Destroy>", restore)

        explanation = tr(
            "Die Diagnose speichert für die letzten sechs Live-Sitzungen nur Ortszeiten, Dauer, "
            "Schritte und Fehlercodes auf diesem Gerät. Sie speichert weder Sprache noch Audio "
            "oder Texte und lädt nichts hoch.",
            "Diagnostics only save local times, durations, stages and error codes for the last six "
            "Live sessions on this device. No speech, audio or text is saved. Nothing is uploaded.")
        tk.Label(top, text=explanation, font=self.t.f(13), fg=MUTED, bg=BASE, justify="left",
                 wraplength=d(590)).pack(anchor="w", padx=d(16), pady=(d(14), d(6)))

        def refresh():
            save.active = live_diagnostics.enabled()
            save.draw()
            report = live_diagnostics.report(explain=diagnostic_hint)
            clear.set_enabled(bool(report))
            box.configure(state="normal")
            box.delete("1.0", "end")
            box.insert("1.0", report or tr("Keine Live-Diagnosen gespeichert.", "No Live diagnostics saved."))
            for index, row in enumerate(report.splitlines(), start=1):
                if row.startswith("→ "):
                    box.tag_add("advice", f"{index}.0", f"{index}.end")
                elif "   SkyUse " in row:
                    box.tag_add("heading", f"{index}.0", f"{index}.end")
            box.yview_moveto(0)
            box.configure(state="disabled")

        def toggle():
            if not live_diagnostics.set_enabled(not save.active):
                messagebox.showerror(title, tr("Einstellung konnte nicht gespeichert werden.",
                                              "Could not save this setting."), parent=top)
            refresh()

        def delete():
            prompt = tr("Alle gespeicherten Live-Diagnosen löschen?", "Clear all saved Live diagnostics?")
            if messagebox.askyesno(title, prompt, default="no", parent=top):
                if not live_diagnostics.clear():
                    messagebox.showerror(title, tr("Live-Diagnosen konnten nicht gelöscht werden.",
                                                  "Could not clear Live diagnostics."), parent=top)
                refresh()

        save = Button(top, self.t, tr("Diagnosen lokal speichern", "Save diagnostics locally"),
                      toggle, kind="check", height=32)
        save.pack(anchor="w", padx=d(16))
        actions = tk.Frame(top, bg=BASE)
        actions.pack(side="bottom", fill="x", padx=d(16), pady=(0, d(14)))
        Button(actions, self.t, tr("Aktualisieren"), refresh).pack(side="left")
        clear = Button(actions, self.t, tr("Löschen"), delete, kind="danger")
        clear.pack(side="left", padx=d(8))
        Button(actions, self.t, tr("Schließen"), top.destroy).pack(side="right")
        body = tk.Frame(top, bg=FIELD)
        body.pack(fill="both", expand=True, padx=d(16), pady=d(12))
        scroll = ttk.Scrollbar(body)
        scroll.pack(side="right", fill="y")
        box = tk.Text(body, font=self.t.f(13), bg=FIELD, fg=TEXT, wrap="word", height=16, width=80,
                      padx=d(12), pady=d(10), relief="flat", highlightthickness=0, yscrollcommand=scroll.set)
        box.tag_configure("advice", foreground=WARN, spacing3=d(8), lmargin2=d(16))
        box.tag_configure("heading", foreground=BLUE, font=self.t.f(13, True), spacing3=d(5))
        scroll.configure(command=box.yview)
        box.pack(fill="both", expand=True)
        refresh()
        center(top, self.root)
        box.focus_set()
        return top

    def show_log(self):
        top = modal(self.root,tr("Letzte Ausgabe"))
        box = tk.Text(top, font=self.t.f(13), bg=FIELD, fg=TEXT, wrap="word", height=20, width=80,
                      padx=self.d(16),pady=self.d(12),relief="flat",highlightthickness=0)
        box.pack(fill="both",expand=True,padx=self.d(15),pady=self.d(15))
        line = tk.Frame(top,bg=BASE)
        line.pack(pady=(0,self.d(14)))
        current = self.job
        views = []
        def display(technical=False):
            if self.job is not current and self.job is not None:
                return
            rows = installation_rows(self.companion) if self.installation_checked and not self.job else ()
            if rows and not views:
                title = tr("Systemprüfung", "System check")
                top.title(title+" – SkyUse")
                box.tag_configure("product", font=self.t.f(17,True), spacing1=self.d(10), spacing3=self.d(5))
                box.tag_configure("ready", foreground=GREEN)
                box.tag_configure("inactive", foreground=MUTED)
                for detail, label in ((False,title), (True,tr("Technische Ausgabe", "Technical output"))):
                    button = Button(line,self.t,label,lambda value=detail:display(value),kind="segment",height=34)
                    button.pack(side="left",padx=self.d(4))
                    views.append(button)
            for index, button in enumerate(views):
                button.active = index == technical
                button.draw()
            box.configure(state="normal")
            box.delete("1.0","end")
            if rows and not technical:
                box.configure(height=10)
                for name, version, status, ready in rows:
                    box.insert("end", (name + "   " + version).rstrip() + "\n", "product")
                    box.insert("end", status + "\n\n", "ready" if ready else "inactive")
                box.see("1.0")
            else:
                box.configure(height=20)
                box.insert("1.0",self.log or tr("Keine Ausgabe verfügbar."))
                box.see("end")
            box.configure(state="disabled")
            if current is not None and current is self.job:
                self.root.after(350, lambda: display() if top.winfo_exists() else None)
        display()
        diagnostics = None

        def open_diagnostics():
            nonlocal diagnostics
            if diagnostics is None or not diagnostics.winfo_exists():
                diagnostics = self.show_diagnostics(top)
            else:
                diagnostics.lift()
                diagnostics.focus_set()

        Button(line, self.t, tr("Live-Diagnose", "Live diagnostics"), open_diagnostics,
               kind="link", height=34).pack(side="left", padx=self.d(6))
        Button(line,self.t,tr("Schließen"),top.destroy).pack(side="right")
        if self.job:
            top.grab_release()
            def stop_here(*_):
                top.destroy()
                if self.job is current:
                    self.stop()
            top.bind("<Escape>",stop_here)
            Button(line,self.t,tr("Stopp"),stop_here,kind="danger",icon="stop").pack(side="right",padx=self.d(10))
        center(top,self.root)
        box.focus_set()

    def stop(self):
        if self.page == "tutorial":
            self.tutorial.stop()
            return "break"
        if self.page=="learn" and (self.search_after is not None or self.search_read is not None):
            self.cancel_search()
            self.show_entries([],self.query.get().strip(),tr("Suche gestoppt."))
            self.note(tr("Suche gestoppt. Gib einen Namen ein oder wähle „Suchen“."))
        if self.job and not self.job.stopping:
            if self.operation == "live":
                self.live.close_phone()
            self.job.stop()
            self.state.configure(text=tr("●   Stoppt"),fg=WARN)
            self.note(tr("Eigene Sitzung beenden …"))

    def close(self):
        if self.listener.pattern:
            self.listener.pattern.close(shutdown=True)
            return
        if self.live.voice_dialog:
            self.live.voice_dialog.close(shutdown=True)
            return
        if self.server_dialog:
            self.server_dialog.close(shutdown=True)
            return
        if self.job:
            self.closing = True
            self.stop()
        else:
            self.listener.dispose()
            self.root.destroy()


def main(argv=None):
    load_language()
    listen = list(argv or ()) == ["--listen"]
    if argv and not listen:
        print(tr("skyuse studio    Öffnet die lokale SkyUse-Oberfläche."))
        print(tr("skyuse studio --listen    Öffnet Live im Modus „Nur Stimme“. Das Mikrofon bleibt aus.",
                 "skyuse studio --listen    Open Live in Voice only mode with the microphone off."))
        return 0 if list(argv) in (["--help"],["-h"]) else 2
    if tk is None:
        print(tr("SkyUse Studio benötigt Tk für Python. Installiere Tk bzw. python3-tk."),file=sys.stderr)
        return 2
    if sys.platform == "win32":
        import ctypes
        from skydive_pipeline.studio_launcher import identify_windows_process, set_windows_icons
        identify_windows_process()
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError,OSError):
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError,OSError):
                pass
    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError as exc:
        print(tr("SkyUse Studio benötigt eine grafische Sitzung. {}", "SkyUse Studio needs a graphical desktop session. {}").format(exc),file=sys.stderr)
        return 2
    from skydive_pipeline.companion_preferences import open_live_page
    from skyuse_profiles import voice_interface
    app = Studio(root, open_live=open_live_page(), open_listen=listen,
                 voice_only=voice_interface(Path(__file__).resolve().parents[1]))
    root.deiconify()
    if sys.platform=="win32" and __name__=="__main__":
        from skyuse_managed_update import on_use
        root.after_idle(on_use)
    release_icons = set_windows_icons(root) if sys.platform == "win32" else None
    if sys.platform == "win32":
        try:
            from skydive_pipeline.studio_tray import Tray
            app.tray = Tray(app)
            root.bind("<Destroy>", lambda event: app.tray.close() if event.widget is root else None, add="+")
        except (OSError, ValueError, ImportError, AttributeError, tk.TclError):
            app.note(tr("Das Symbol im Infobereich ist nicht verfügbar.",
                        "The notification icon is unavailable."), WARN)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        app.close()
        if app.job:
            root.mainloop()
    finally:
        if app.tray:
            app.tray.close()
        if release_icons:
            release_icons()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
