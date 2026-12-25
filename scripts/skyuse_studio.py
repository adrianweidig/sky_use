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
except ImportError:
    tk = None


PAGES = {
    "task": ("Aufgabe", "Neue Aufgabe", "Beschreibe dein Ziel und lege fest, was SkyUse sehen darf."),
    "learn": ("Lernmodus", "Lernmodus", "Finde installierte Programme über ein lokales Verzeichnis."),
    "settings": ("Verbindung", "Verbindung", "Wähle die Dienste für diese Sitzung. Zugangsdaten bleiben außerhalb von Studio."),
}
SOURCES = ((spec.TEXT, "Text", "text"), (spec.MIC, "Mikrofon", "mic"), (spec.WAV, "WAV", "folder"))
PAGE_SIZE = 10


def decision_note(info):
    state = info.get("state")
    if state in ("ready", "configured"):
        source = "Modellmanager meldet Bereitschaft" if state == "ready" else "Lokaler Dienst eingerichtet, noch ungeprüft"
        inputs = "Text und Bild" if "image" in info.get("capabilities", ()) else "Text"
        return f"{source}  ·  {inputs}  ·  „local“ nutzt Regeln."
    reason = {"missing":"Kein lokaler Dienst gemeldet.", "expired":"Dienstmeldung abgelaufen.",
              "off":"Entscheidungsdienst ausgeschaltet.", "disabled":"Modellwahl deaktiviert.",
              "untrusted":"Dienst nicht freigegeben.", "invalid":"Dienstmeldung ungültig.",
              "remote":"„skyuse“ benötigt einen lokalen Dienst."}.get(state)
    if reason:
        return reason + "  „local“ nutzt Regeln ohne zusätzliches Modell."
    return "Dienstmeldung prüfen  ·  „local“ nutzt Regeln ohne zusätzliches Modell."


MODES = ((spec.DRY, "Trockenlauf"), (spec.LIVE, "Live"))
NATIVE_MODES = ((spec.DRY, "Trockenlauf"), (spec.GUIDE, "Anleiten"), (spec.BACKGROUND, "Hintergrund"))
REASONS = {
    "focus_denied": "Windows hat den Fokuswechsel abgelehnt. Prüfe das Zielfenster, bevor du fortfährst.",
    "target_not_in_foreground": "Aktiviere das Ziel über „Fenster beim Start in den Vordergrund holen“.",
    "external_model_requires_allow_hosted": "Externe Anbieter sind für den Ausschnitt unter „Verbindung“ gesperrt.",
    "provide_a_planner_for_this_task": "Wähle unter „Verbindung“ einen Planer oder setze einen Direktbefehl als Beispiel ein.",
    "companion_required": "Nutze einen lokalen Direktbefehl oder richte Freefall unter „Verbindung“ ein.",
    "needs_input": "Die Sitzung benötigt deine Entscheidung. Prüfe die letzte Ausgabe.",
    "action_unconfirmed_check_effect": "Aktion unbestätigt. Prüfe den Zustand vor weiteren Eingaben.",
    "preview_no_target": "Ziel nicht eindeutig. Wähle einen Ausschnitt mit vollständig sichtbarem Ziel.",
    "preview_changed": "Ziel hat sich verändert. Prüfe das Fenster und wähle den Ausschnitt neu.",
    "stale_target": "Das Bild hat sich vor der Eingabe verändert. Prüfe das Ziel erneut.",
    "manual_stop": "Eingaben angehalten. Prüfe das Ziel, bevor du fortfährst.",
    "invalid_local_sequence": "Nutze einen Befehl pro Zeile mit Anführungszeichen. Beispiel  ·  Klicke auf „Weiter“.",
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


def safe_log(raw):
    """Keep the last diagnostics in memory. Never write Studio logs to disk."""
    value = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", raw)
    value = re.sub(r"""(?i)(bearer|api[_-]?key|token|password)["'\s:=]+[^\s,;]+""", r"\1 •••", value)
    return re.sub(r"\b(?:sk-|ghp_)[a-zA-Z0-9_-]{8,}", "•••", value)[-16000:]


def shortened(text, size=60):
    return text if len(text) <= size else text[:size-1] + "…"


def pilot_status(result, mode):
    """Keep accepted input, an observed goal and a dry run distinct."""
    dry = mode == spec.DRY
    if result.get("reason") == "goal_not_observed" or result.get("outcome") == "unverified":
        return "Erfolgszeile nicht erkannt. Prüfe den Zustand vor dem nächsten Versuch.", WARN
    if result.get("effect_unknown") is True:
        return "Wirkung der Eingabe unklar. Prüfe das Ergebnis vor dem nächsten Versuch.", WARN
    if result.get("outcome") != "completed":
        return "Sitzung beendet. Der Erfolg ist nicht bestätigt.", WARN
    if result.get("verified") is True:
        message = "Ziel bereits sichtbar." if result.get("applied")==0 else "Erfolgszeile bestätigt."
        return ("Trockenlauf beendet. " if dry else "") + message, GREEN
    if dry:
        return f"Trockenlauf beendet  ·  {result.get('actions',0)} geplante Aktionen.", MUTED
    if result.get("applied")==0:
        return "Keine Eingaben ausgeführt. Ergebnis nicht separat bestätigt.", MUTED
    return "Ausgeführt, Ergebnis nicht separat bestätigt.", MUTED


class Studio:
    def __init__(self, root, *, platform=sys.platform, runner=Runner, auto_status=True):
        self.root, self.platform, self.runner = root, platform, runner
        self.t = Theme(root)
        self.d = d = self.t.d
        self.keys = "⌘" if platform == "darwin" else "Strg"
        self.page, self.mode, self.source = "task", spec.DRY, spec.TEXT
        self.engine = spec.PILOT if spec.supports_pilot(platform) else spec.NATIVE
        self.has_screen = platform in ("win32","darwin")
        self.target, self.size, self.region = {}, (), ()
        self.companion, self.catalog, self.found, self.mac = {}, {}, [], {}
        self.job, self.closing, self.draft, self.editor, self.log = None, False, "", None, ""
        self.provider, self.decider, self.stt = tk.StringVar(root), tk.StringVar(root, "local"), tk.StringVar(root, "parakeet:v3")
        self.audio, self.private, self.query = tk.StringVar(root), tk.StringVar(root), tk.StringVar(root)
        self.success_label = tk.StringVar(root)
        self.activate, self.hosted, self.pipewire = (tk.BooleanVar(root) for _ in range(3))
        if platform == "linux" and not spec.supports_pilot(platform):
            self.pipewire.set(True)
        self.search_term = ""
        self.catalog_offset = 0
        self.search_after = self.search_read = self.search_pool = None
        self.query.trace_add("write", self.invalidate)
        root.bind("<Destroy>",self.dispose_search,add="+")
        root.title("SkyUse Studio")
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
        footer = tk.Frame(body, bg=BASE, height=d(40))
        footer.pack(side="bottom", fill="x")
        footer.pack_propagate(False)
        self.details = Button(footer, self.t, "Details", self.show_log, kind="link", height=32)
        self.details.pack(side="right")
        self.abort = Button(footer,self.t,"Stopp",self.stop,icon="stop",kind="danger",height=32)
        self.status = self.t.label(footer, size=12, color=MUTED)
        self.status.pack(side="left", fill="x", expand=True)
        self.panel = tk.Frame(body, bg=BASE)
        self.panel.pack(fill="both", expand=True)
        mod = "Command" if platform == "darwin" else "Control"
        for i, key in enumerate(PAGES, start=1):
            root.bind(f"<{mod}-Key-{i}>", lambda e, name=key: self.go(name))
        root.bind(f"<{mod}-Return>", self.primary)
        root.bind("<Escape>", lambda e: self.stop())
        self.render()
        self.note("SkyUse erfasst aktuell weder Bildschirm noch Mikrofon.")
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
        brand = tk.Frame(side, bg=SIDE)
        brand.pack(fill="x", padx=d(22), pady=(d(29),d(43)))
        t.logo(brand).pack(side="left", padx=(0,d(10)))
        t.label(brand, "SkyUse", 22, bold=True).pack(fill="x")
        t.label(brand, "S T U D I O", 10, PINK, True).pack(fill="x")
        self.nav = {}
        for key, (title, *_) in PAGES.items():
            button = Button(side,t,title,lambda name=key: self.go(name), kind="nav", icon=key,
                            size=14, height=47, aligned=True)
            button.pack(fill="x", padx=d(14), pady=d(3))
            self.nav[key] = button
        info = tk.Frame(side, bg=SIDE)
        info.pack(side="bottom", fill="x", padx=d(22), pady=d(34))
        self.install_state = t.label(info, size=12, bold=True)
        self.install_state.pack(fill="x", pady=(0,d(18)))
        tk.Frame(info, height=1, bg=LINE).pack(fill="x", pady=(0,d(18)))
        for key, action in ((self.keys+" + 1–3","Wechseln"),(self.keys+" + ↵","Starten"),("Esc","Stoppen")):
            row = self.row(info,27)
            t.label(row,key,12,MUTED).pack(side="left")
            t.label(row,action,12,DIM).pack(side="right")

    @property
    def enabled(self):
        return self.companion.get("enabled") is True

    def note(self, text, color=MUTED):
        self.status.configure(text=shortened(" ".join(str(text).split()),94), fg=color)

    def set_busy(self, busy):
        for btn in self.nav.values():
            btn.set_enabled(not busy)
        label, color = ("●   Aktiv", PINK) if busy else ("●   Bereit", GREEN)
        self.state.configure(text=label, fg=color)
        if self.editor is not None:
            self.editor.config(state="disabled" if busy else "normal")
        if busy and self.page != "task":
            self.abort.pack(side="right",before=self.status)
        else:
            self.abort.pack_forget()
        if hasattr(self, "action") and self.action.winfo_exists():
            self.action.set_enabled(not busy)
        if hasattr(self, "stop_button") and self.stop_button.winfo_exists():
            self.stop_button.set_enabled(busy)

    def go(self, page):
        if self.job:
            return "break"
        self.cancel_search()
        self.found, self.search_term, self.catalog_offset = [], "", 0
        self.page = page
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
        for name, button in self.nav.items():
            button.active = name == self.page
            button.draw()
        _, title, subtitle = PAGES[self.page]
        self.title.configure(text=title)
        self.subtitle.configure(text=subtitle)
        self.install_state.configure(text="Freefall bereit" if self.enabled else "Freefall einrichten",
                                     fg=GREEN if self.enabled else WARN)
        {"task":self.task_page, "learn":self.learn_page, "settings":self.settings_page}[self.page]()
        self.set_busy(bool(self.job))

    def select(self, attr, value):
        if self.job:
            return
        if attr == "engine" and value != self.engine:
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
        if self.job:
            return "break"
        if self.page == "task":
            self.start()
        elif self.page == "learn":
            self.find()
        else:
            self.go("task")
        return "break"

    def task_page(self):
        t,d = self.t, self.d
        pilot, native = self.engine == spec.PILOT, self.engine == spec.NATIVE
        card = self.card(205)
        row = self.row(card, 39, 12)
        t.label(row, "Dein Auftrag", 17, bold=True).pack(side="left")
        draft = self.source != spec.TEXT and self.engine != spec.FREEFALL
        self.group(row,"source",SOURCES)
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
            hint = t.label(entry, "Was soll SkyUse für dich tun?", 15, DIM)
            hint.bind("<Button-1>", lambda e: entry.focus_set())
            def placeholder(*_):
                if entry.focus_get() == entry or entry.get("1.0","end-1c"):
                    hint.place_forget()
                else:
                    hint.place(x=d(3), y=d(3))
            entry.bind("<FocusIn>", placeholder)
            entry.bind("<FocusOut>", placeholder)
            placeholder()
            row = self.row(card,32)
            t.label(row, "Direktbefehl oder Ziel" if pilot else "Ziel in eigenen Worten",12,MUTED).pack(side="left")
            Button(row,t,"Beispiel einsetzen",self.example,kind="link",height=30).pack(side="right")
        else:
            area = tk.Frame(card,bg=FIELD,padx=d(16),pady=d(15))
            area.pack(fill="both",expand=True)
            if self.source == spec.MIC:
                t.label(area,"Das Mikrofon bleibt bis zur Freigabe aus.",15,bold=True).pack(fill="x")
                t.label(area,"Ein Diktat bis zur ersten Sprechpause, höchstens 20 Sekunden." if draft else
                        "Beschreibe nach dem Start, was auf dem Bildschirm passieren soll.",13,MUTED
                        ).pack(fill="x",pady=d(9))
            else:
                Button(area,t,"WAV auswählen",self.pick_audio,icon="folder").pack(side="right")
                t.label(area,shortened(Path(self.audio.get()).name or "Keine Datei gewählt",47),15,bold=True
                        ).pack(fill="x")
                t.label(area,"16-Bit-PCM · bis zu 30 Sekunden" if draft else "16-Bit-PCM · WAV-Datei",
                        13,MUTED).pack(fill="x",pady=d(9))
            t.label(area,"Spracherkennung  ·  "+shortened(self.stt.get(),60),12,BLUE).pack(fill="x")
        card = self.card(202)
        row = self.row(card,39,9)
        t.label(row,"Steuerung",17,bold=True).pack(side="left")
        engines = [(spec.FREEFALL,"Freefall")] if self.has_screen else []
        if spec.supports_pilot(self.platform):
            engines.insert(0,(spec.PILOT,"Fensterausschnitt"))
        if self.platform in ("win32","linux"):
            engines.append((spec.NATIVE,"Nativer Client"))
        self.group(row,"engine",engines)
        row = self.row(card,38,3)
        if pilot:
            Button(row,t,"Fenster wählen",self.pick_window,icon="window").pack(side="left",padx=(0,d(15)))
            label = "Noch kein Bereich ausgewählt"
            if self.target:
                x,y,w,h = self.region
                label = f"{shortened(self.target.get('app') or 'App',28)}   ·   {w} × {h} ab ({x}, {y})"
            t.label(row,label,14,TEXT if self.target else MUTED).pack(side="left")
            line = self.row(card,34)
            t.check(line,"Fenster in den Vordergrund holen",self.activate).pack(side="left")
            t.label(line,"Erfolgszeile (optional)",13,MUTED).pack(side="left",padx=(d(24),d(12)))
            t.entry(line,self.success_label,width=14).pack(side="left",fill="both",expand=True)
        elif native:
            t.label(row,"Nur diese App",13,MUTED).pack(side="left",padx=(0,d(14)))
            t.entry(row,self.private).pack(side="left",fill="x",expand=True,ipady=d(8))
            if self.platform == "linux":
                t.check(row,"Wayland",self.pipewire).pack(side="right",padx=(d(10),0))
            t.label(card,"Ohne App-Namen erfasst der Client den Bildschirm. Im Hintergrund ist der Name erforderlich.",
                    13,WARN).pack(fill="x",pady=d(5))
        else:
            t.label(row,"Gesamter Bildschirm",15,WARN,True).pack(side="left")
            if self.platform == "darwin":
                Button(row,t,"Mac-App",lambda: self.go("settings"),kind="link").pack(side="right")
            t.label(card,"Auch im Trockenlauf entstehen Bilder. Schließe vorher vertrauliche Inhalte.",
                    13,MUTED).pack(fill="x",pady=d(5))
        row = self.row(card,35)
        Button(row,t,"Verbindung ändern",lambda: self.go("settings"),kind="link",height=32).pack(side="right")
        provider = self.provider.get().strip() or ("Direktbefehl" if pilot else "Planer wählen")
        t.label(row, shortened(provider,31)+"  ·  Entscheidung  "+shortened(self.decider.get(),19),
                13,BLUE).pack(side="left")
        card = self.card(103,bottom=0,pad=17)
        row = self.row(card,41,7)
        ready = self.enabled or (pilot and not draft and not self.provider.get().strip())
        action_name = ("Als Entwurf" if draft else "Starten") if ready else "Einrichten"
        self.action = Button(row,t,action_name,self.start,kind="primary",
                             icon=("mic" if draft else "start") if ready else "settings",height=41,size=14,width=149)
        self.action.pack(side="right")
        self.stop_button = Button(row,t,"Stopp",self.stop,icon="stop",kind="danger",height=41)
        self.stop_button.pack(side="right",padx=d(10))
        if draft:
            t.label(row,"Lokales Diktat",15,TEXT,True).pack(side="left")
            t.label(card,"Nur Text in Studio. Prüfe den Entwurf, bevor du die Aufgabe startest.",13,MUTED).pack(fill="x")
            return
        segments(row,t,NATIVE_MODES if native else MODES,self.mode,lambda v:self.select("mode",v)).pack(side="left")
        label = {spec.DRY:"SkyUse zeigt den Plan und führt keine Eingaben aus.",
                 spec.LIVE:"Live erlaubt Maus- und Tastatureingaben nach deiner Freigabe.",
                 spec.GUIDE:"Der Client zeigt die Schritte an. Du bedienst die App selbst.",
                 spec.BACKGROUND:"Der Client darf in der angegebenen App im Hintergrund handeln."}[self.mode]
        t.label(card,label,13,MUTED if self.mode in (spec.DRY,spec.GUIDE) else PINK).pack(fill="x")

    @staticmethod
    def traverse(widget, forward):
        (widget.tk_focusNext() if forward else widget.tk_focusPrev()).focus_set()
        return "break"

    def example(self):
        if self.job or not self.editor:
            return
        if self.editor.get("1.0","end-1c").strip() and not self.ask("Auftrag ersetzen", "Das Beispiel anstelle deines Auftrags einsetzen?"):
            return
        self.editor.delete("1.0","end")
        self.editor.insert("1.0", ("scroll down" if self.enabled else "Drücke „Tab“") if self.engine == spec.PILOT else
                           "Zeige mir, wo ich die Ansicht vergrößern kann.")
        self.editor.focus_set()

    def pick_audio(self):
        if not self.job:
            path = filedialog.askopenfilename(parent=self.root,title="WAV auswählen",filetypes=[("WAV","*.wav")])
            if path:
                self.audio.set(path)
                self.render()

    def pick_window(self):
        self.run(["windows"],"Fenster ermitteln",self.show_windows)

    def show_windows(self, payload):
        windows = payload.get("windows") or []
        if not windows:
            self.note("Keine sichtbaren Fenster gefunden. Öffne zuerst die gewünschte App.",WARN)
            return
        Picker(self.root,self.t,windows,self.target.get("window"),self.region,self.bind_window)
        self.note("Fensterliste geladen. Die Skizze verwendet nur Fenstermaße.")

    def bind_window(self, window, size, region):
        if self.target and window.get("window") != self.target.get("window"):
            self.success_label.set("")
        self.target, self.size, self.region = window,size,region
        self.activate.set(False)
        self.render()

    def start(self):
        if self.job:
            return
        goal = self.editor.get("1.0","end-1c") if self.editor else ""
        if self.engine == spec.PILOT and self.source == spec.TEXT and not self.target:
            name = spec.application_search(goal)
            if name:
                # Only prefill local search. No scan, model call, launch or captured pixels.
                self.mode = spec.DRY
                self.activate.set(False)
                self.hosted.set(False)
                self.query.set(name)
                self.go("learn")
                return
        if not self.enabled and (self.engine != spec.PILOT or self.source != spec.TEXT or self.provider.get().strip()):
            self.go("settings")
            return
        if (self.source != spec.TEXT and self.stt.get().strip() in spec.BUNDLED_STT
                and not self.companion.get("local_stt")):
            self.note("Unter „Verbindung“ zuerst die lokale Sprache einrichten oder einen anderen Dienst wählen.",WARN)
            return
        try:
            if self.source != spec.TEXT and self.engine != spec.FREEFALL:
                plan = spec.dictation(self.source, self.audio.get(), self.stt.get().strip())
                if self.ask("Lokales Diktat starten?", plan.disclosure):
                    self.activate.set(False)
                    self.hosted.set(False)
                    self.mode = spec.DRY
                    self.run(plan.args,"Diktat · Esc zum Stoppen",self.dictated)
                return
            plan = spec.Task(engine=self.engine, mode=self.mode, source=self.source, text=goal,
                             audio=self.audio.get(), provider=self.provider.get(), decider=self.decider.get(),
                             stt=self.stt.get(), window=self.target.get("window",""), app=self.target.get("app",""),
                             size=self.size, region=self.region, activate=self.activate.get(),
                             success_label=self.success_label.get(),
                             private=self.private.get(), allow_hosted=self.hosted.get(),
                             pipewire=self.pipewire.get()).plan(enabled=self.enabled,platform=self.platform)
        except ValueError as exc:
            self.note(str(exc),WARN)
            return
        mode = dict(NATIVE_MODES+MODES)[self.mode]
        if self.ask(mode+" starten?",plan.disclosure):
            self.hosted.set(False)
            self.run(plan.args,mode,self.finished,interactive=plan.interactive)

    def dictated(self, result):
        text = result.get("text")
        if (result.get("applied") != 0 or not isinstance(text,str) or not text.strip()
                or not text.isprintable() or len(text) > 1024):
            self.note(REASONS["dictation_empty"], WARN)
            return
        self.source = spec.TEXT
        self.draft = (self.draft + "\n" if self.draft else "") + text
        self.render()
        self.editor.see("end")
        self.note("Entwurf ergänzt. Prüfe den Text und starte die Aufgabe bei Bedarf separat.")

    def finished(self, result):
        if self.engine == spec.PILOT:
            self.note(*pilot_status(result,self.mode))
        else:
            self.note("Sitzung beendet. Das Ergebnis findest du unter „Details“." if self.platform != "win32"
                      or self.mode == spec.DRY and self.engine != spec.NATIVE else "Sitzung im Terminal beendet.")
        self.mode = spec.DRY
        self.activate.set(False)
        self.render()

    def index_summary(self):
        t,d = self.t,self.d
        card = self.index_card
        for child in card.winfo_children():
            child.destroy()
        row = self.row(card,37,5)
        t.label(row,"Lokaler App-Index",17,bold=True).pack(side="left")
        if self.catalog.get("enabled"):
            Button(row,t,"Löschen",self.clear,kind="danger",height=35).pack(side="right")
        Button(row,t,"Aktualisieren" if self.catalog.get("enabled") else "Apps erfassen",self.scan,
               icon="add",height=35).pack(side="right",padx=d(10))
        row = self.row(card,46,6)
        updated = self.catalog.get("updated_at")
        date = "Noch nie"
        if updated:
            try:
                from datetime import datetime
                date = datetime.fromisoformat(str(updated).replace("Z","+00:00")).astimezone().strftime("%d.%m.%Y  ·  %H.%M Uhr")
            except ValueError:
                date = shortened(str(updated),25)
        for key, value in (("PROGRAMME", self.catalog.get("apps","–")),
                           ("STARTBAR", self.catalog.get("launchable","–")), ("ZULETZT AKTUALISIERT",date)):
            col = tk.Frame(row,bg=CARD)
            col.pack(side="left",expand=True,fill="both")
            t.label(col,key,10,DIM,True).pack(fill="x")
            t.label(col,str(value),18,TEXT,True).pack(fill="x",pady=d(2))
        t.label(card,"Lokal gespeichert werden App-Einträge, Spitznamen und die Anzahl angeforderter Starts.",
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
        self.action = Button(row,t,"Suchen",self.find,icon="search",kind="primary")
        self.action.pack(side="right",padx=(d(10),0))
        entry = self.search_entry = t.entry(row,self.query,width=10)
        entry.pack(side="left",fill="both",expand=True)
        entry.bind("<Return>",lambda e:self.find())
        entry.bind("<Prior>",lambda e:self.turn_page(-1))
        entry.bind("<Next>",lambda e:self.turn_page(1))
        panel, self.tree = table(card,t,(("app","Programm",360,True),("score","Treffer",110,False),
                                          ("status","Startbar",130,False)),[])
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
            self.window_btn = Button(row,t,"Fenster wählen",self.choose_window,icon="window",kind="primary")
            self.window_btn.pack(side="right",anchor="s",padx=(d(10),0))
            self.window_btn.set_enabled(False)
        self.open_btn = Button(row,t,"App öffnen",self.open_selected,icon="arrow")
        self.open_btn.pack(side="right",anchor="s")
        self.open_btn.set_enabled(False)
        self.remember_btn = Button(row,t,"Spitznamen",self.remember,kind="link")
        self.remember_btn.pack(side="right",anchor="s",padx=d(10))
        self.remember_btn.set_enabled(False)
        self.pick_after_open = tk.BooleanVar(self.root,False)
        if pilot:
            t.check(row,"Nach Start Fenster wählen",self.pick_after_open).pack(side="left",pady=(d(8),0))
        else:
            t.label(row,"Start erst nach deiner Bestätigung.",12,MUTED).pack(side="left",pady=(d(8),0))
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
                             "Ja" if row.get("launchable") is True else "Nur Anzeige"))
        self.tree.yview_moveto(0)
        if rows:
            self.empty_list.place_forget()
        else:
            if not message:
                message = ("Noch keine Apps erfasst.\nStarte mit „Apps erfassen“." if not self.catalog.get("enabled")
                           else "Keine passenden Apps gefunden." if term else "Keine Apps im lokalen Verzeichnis.")
            self.empty_list.config(text=message)
            self.empty_list.place(x=0,y=0,relwidth=1,relheight=1)
        count = self.catalog.get("apps",0)
        self.previous.set_enabled(bool(rows) and not term and self.catalog_offset>0)
        self.next_page.set_enabled(bool(rows) and not term and self.catalog.get("more",False))
        if not term and count>PAGE_SIZE:
            start = self.catalog_offset
            caption = f"{start+1}–{start+len(rows)} von {count}" if rows else "…"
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
            self.note("Einige Quellen waren nicht verfügbar. Aktualisiere bei Bedarf den App-Index.",WARN)
        elif not data["enabled"]:
            self.note("Der lokale Index ist leer.")
        elif term:
            self.note(f"{len(rows)} Treffer im lokalen Verzeichnis." if len(rows)<PAGE_SIZE else
                      "Die ersten 10 Treffer. Verfeinere bei Bedarf die Suche.")
        else:
            self.note("Gib einen App-Namen oder Spitznamen ein, um die Liste zu filtern.")

    def scan(self):
        if not self.job and self.ask("Apps erfassen?",
                "SkyUse speichert Einträge installierter Programme lokal. Spitznamen und die Anzahl "
                "angeforderter Starts helfen bei der Suche. Der Vorgang aktualisiert den Index und öffnet keine App."):
            self.query.set("")
            self.run(["learn","scan"],"Programme erfassen",self.catalog_result)

    def clear(self):
        if not self.job and self.ask("Lokalen Index löschen?",
                "Alle erfassten Einträge, Spitznamen und Zähler werden aus dem SkyUse-Verzeichnis entfernt. "
                "Die installierten Programme bleiben erhalten."):
            self.query.set("")
            self.run(["learn","clear","--confirm"],"Verzeichnis löschen",self.catalog_result)

    def cancel_search(self):
        if self.search_after is not None:
            self.root.after_cancel(self.search_after)
            self.search_after = None
        if self.search_read is not None:
            self.search_read.cancel()
            self.search_read = None

    def dispose_search(self, event):
        if event.widget is self.root:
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
        self.show_entries([],term,"Lokalen Index lesen …")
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
                message = ("Bitte einen kurzen App-Namen ohne Pfad eingeben." if term else
                           "Der lokale Index konnte nicht gelesen werden.")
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
            self.show_entries([],self.query.get().strip(),"Lokalen Index lesen …")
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
                self.run(["windows"],"Sichtbare Fenster ermitteln",lambda data:display(data,False))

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
            self.note("Ausschnitt übernommen. Prüfe deinen Auftrag vor dem Trockenlauf.")

        def display(payload, filtered=True):
            if not current():
                self.note("Die Auswahl wurde geändert. Wähle das gewünschte Fenster erneut.",WARN)
                return
            windows = payload.get("windows") or []
            if filtered and (not windows or payload.get("matched_by") != "local_app_index"):
                message = {
                    "ambiguous": "Mehrere Programme teilen sich dieselbe Fensterkennung.",
                    "no_binding": "Die App hat keine eindeutige Fensterkennung.",
                    "index_changed": "Der Eintrag hat sich geändert. Aktualisiere bei Bedarf den Index.",
                }.get(payload.get("reason"),"Kein passendes Fenster ist sichtbar.")
                self.note(message,WARN)
                if self.ask("Fenster manuell wählen?",f"„{name}“\n\n{message}\n\n"
                            "Alle sichtbaren Fenster ohne Titel anzeigen? Dabei wird keine App gestartet."):
                    all_windows()
                return
            if not windows:
                self.note("Kein Fenster sichtbar. Öffne zuerst die gewünschte App und wähle ihr Fenster.",WARN)
                return
            Picker(self.root,self.t,windows,None,(),adopt,app_name=name if filtered else "",
                   show_all=all_windows if filtered else None)
            self.note("Wähle ein Fenster und bestätige den Ausschnitt für deine Aufgabe.")

        if launched is None:
            self.run(["windows","--app-id",item],"Passende Fenster ermitteln",display)
        elif (launched.get("id") != item or launched.get("launched") is not True
              or launched.get("window_state") not in ("visible","multiple") or not launched.get("windows")
              or launched.get("matched_by") != "local_app_index" or launched.get("error")):
            self.note("Start angefordert. Prüfe mit „Fenster wählen“, ob die App inzwischen sichtbar ist.",WARN)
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
            self.note("Die App ist nicht mehr verfügbar. Aktualisiere das lokale Verzeichnis.", WARN)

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
        extra = "\nAnschließend passende Fenster zur Auswahl anzeigen." if pick else ""
        if not self.ask("App öffnen?",f"„{name}“ jetzt auf diesem Gerät starten?{extra}\n\nLokale ID  ·  {row['id']}"):
            return "break"
        if self.current_app().get("id") != row["id"]:
            self.note("Die Auswahl wurde geändert. Die App wurde nicht gestartet.",WARN)
            return "break"
        if pick:
            args += ["--wait-window-ms","2000"]
        def opened(data):
            if data.get("launched") is not True:
                self.note("Die App wurde nicht geöffnet.",WARN)
            elif not pick:
                self.note("Programmstart angefordert.")
            elif self.current_app().get("id") != row["id"]:
                self.note("Start angefordert. Auswahl geändert. Prüfe das Fenster separat.",WARN)
            else:
                self.choose_window(launched=data)
        self.run(args,"Programm starten",opened)
        return "break"

    def settings_page(self):
        t,d = self.t,self.d
        card = self.card(127)
        row = self.row(card,36,9)
        t.label(row,"Freefall",17,bold=True).pack(side="left")
        if not self.enabled:
            Button(row,t,"Einrichten",self.install,icon="add",kind="primary",height=36).pack(side="right")
        else:
            Button(row,t,"Status prüfen",self.refresh,icon="check",height=35).pack(side="right")
        count = len(self.companion.get("tools") or [])
        value = (f"Version {self.companion.get('version','–')}    ·    {count} Werkzeuge verfügbar"
                 if self.enabled else "Für Modellplanung, Sprache und native Clients kannst du Freefall ergänzen.")
        t.label(card,value,13,TEXT).pack(fill="x")
        decision = self.companion.get("decision") or {}
        t.label(card,decision_note(decision),12,MUTED).pack(fill="x",pady=d(5))
        card = self.card(248)
        row = self.row(card,29,6)
        t.label(row,"Modelle",17,bold=True).pack(side="left")
        Button(row,t,"Standardwerte",self.defaults,kind="link",height=28).pack(side="right")
        fields = [("Planung",self.provider,"leer für Direktbefehle  ·  vllm:Modell"),
                  ("Entscheidung",self.decider,""),
                  ("Spracherkennung",self.stt,"parakeet:v3  ·  whisper:small")]
        for label,var,hint in fields:
            row = self.row(card,35,7)
            t.label(row,label,13,MUTED,width=17).pack(side="left")
            t.entry(row,var,width=22).pack(side="left",fill="both",expand=True)
            if var is self.decider:
                self.rules_button = Button(row,t,"local · Regeln",lambda:self.decider.set("local"),height=32,size=12)
                self.rules_button.pack(side="left",padx=(d(14),d(6)))
                self.model_button = Button(row,t,"skyuse · Modell",lambda:self.decider.set("skyuse"),height=32,size=12)
                self.model_button.pack(side="left")
                self.model_button.set_enabled(self.enabled and decision.get("state") in ("ready","configured"))
            else:
                t.label(row,hint,12,MUTED,width=36).pack(side="left",padx=(d(14),0))
        if spec.supports_pilot(self.platform):
            t.check(card,"Externe Dienste beim nächsten Start mit Fensterausschnitt erlauben",self.hosted
                    ).pack(fill="x",pady=d(5))
        else:
            t.label(card,"Wähle für Freefall einen Planer mit Bildverarbeitung und Werkzeugen.",13,MUTED).pack(fill="x")
        card = self.card(124,bottom=0)
        row = self.row(card,39,8)
        self.action = Button(row,t,"Zur Aufgabe",lambda:self.go("task"),kind="primary",icon="arrow")
        self.action.pack(side="right")
        local_stt = self.companion.get("local_stt") is True
        audio = Button(row,t,"Sprachmodell laden" if local_stt else "Lokale Sprache einrichten",
                       self.install_speech,icon="mic",height=37)
        audio.pack(side="left")
        audio.set_enabled(self.enabled)
        if self.platform == "darwin":
            app = Button(row,t,"Mac-App öffnen" if self.mac.get("built_for_current_sources") else "Mac-App bauen",
                         self.mac_action,height=37)
            app.pack(side="left",padx=d(10))
            app.set_enabled(self.enabled and self.mac.get("macos_14_or_later") is True)
        t.label(card,"Für lokale Sprache benötigst du die Spracherweiterung und ein heruntergeladenes Modell.",
                12,MUTED).pack(fill="x",pady=d(4))

    def defaults(self):
        if not self.job:
            self.provider.set("")
            self.decider.set("local")
            self.stt.set("parakeet:v3")
            self.hosted.set(False)

    def refresh(self):
        args = ["companion","status"]
        if self.page == "settings":
            args.append("--decision")
        self.run(args,"Installation prüfen",self.config_result)

    def config_result(self, data):
        self.companion = data
        self.render()
        self.note("SkyUse erfasst aktuell weder Bildschirm noch Mikrofon." if self.enabled else
                  "Freefall unter „Verbindung“ einrichten. Die lokale App-Suche ist bereits verfügbar.")
        if self.page == "settings" and self.platform == "darwin" and self.enabled:
            def check_mac(payload):
                self.mac = payload
                self.render()
                self.note("Menüleisten-App geprüft. Öffne sie für die native Steuerung ab macOS 14.")
            self.run(["app","status"],"Mac-App prüfen",check_mac)

    def install(self, local=False):
        if self.job:
            return
        message = ("Die lokale Spracherweiterung benötigt Python 3.12 oder 3.13. " if local else "")
        message += ("SkyUse lädt Python-Pakete aus dem Internet, richtet Freefall ein und aktiviert "
                    "die zugehörigen Werkzeuge für neue Sitzungen. Es wird kein Modell gestartet.")
        if self.ask("Erweiterung installieren?",message):
            self.run(["companion","install"]+(["--local-stt"] if local else []),
                     "Erweiterung installieren",lambda _:self.refresh())

    def install_speech(self):
        if self.job or not self.enabled:
            return
        if not self.companion.get("local_stt"):
            self.install(True)
            return
        stt = self.stt.get().strip()
        if stt not in spec.BUNDLED_STT:
            self.note("Wähle parakeet:v3, canary:180m-flash, whisper:small oder whisper:turbo aus.",WARN)
        elif self.ask("Sprachmodell laden?",f"„{stt}“ aus dem Internet auf dieses Gerät herunterladen?"):
            self.run(["freefall","speech-model","install",stt],"Sprachmodell laden",lambda _:
                     self.note("Sprachmodell installiert."))

    def mac_action(self):
        if self.job or not self.enabled:
            return
        if self.mac.get("built_for_current_sources"):
            if self.ask("Mac-App öffnen?", "Die Menüleisten-App läuft eigenständig und verwaltet ihre Freigaben selbst. "
                        "Beende sie über das Menüleistensymbol."):
                self.run(["app","open"],"Mac-App öffnen",lambda _:self.note("Die Mac-App läuft eigenständig."))
        elif self.ask("Mac-App bauen?", "Den mitgelieferten Quellcode mit Swift 6 und den Apple-Entwicklertools "
                      "auf diesem Mac bauen?"):
            self.run(["app","build"],"Mac-App bauen",lambda _:self.refresh())

    def ask(self, title, text):
        return messagebox.askyesno(title, text, parent=self.root, default="no", icon="question")

    def run(self, args, label, callback, *, interactive=False):
        if self.job or self.closing:
            return
        try:
            self.job = self.runner(args,interactive=interactive)
        except (ValueError,OSError) as exc:
            self.note(safe_log(str(exc)),WARN)
            return
        self.callback, self.label = callback, label
        self.operation = args[0]
        self.parts, self.log = {"out":"","err":""}, ""
        self.set_busy(True)
        message = label+" …"
        if self.job.terminal:
            message = label+"  ·  Freigaben im Terminal. Im Studio stoppt Esc, im Ziel zweimal Esc."
        elif args[0] == "pilot":
            message = label+"  ·  Esc stoppt die Sitzung."
        elif interactive:
            message = label+"  ·  Im Studio mit Esc stoppen."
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
            token, yes = "ja","y"
        elif output.endswith("Press Enter to accept, or type n and Enter to stop:"):
            token, yes = "ja",""
        else:
            return
        reply = simpledialog.askstring("Freigabe im Terminal",
            safe_log(output)[-850:]+f"\n\nFür diese Freigabe „{token}“ eingeben. Abbrechen lehnt ab.",
            parent=self.root)
        try:
            self.job.answer(yes if reply == token else "n")
        except OSError:
            self.stop()

    def done(self, code):
        stopped, self.job = self.job.stopping, None
        parts, self.parts = self.parts, {}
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
        if (not stopped and self.operation == "pilot"
                and (payload.get("outcome") == "unverified" or payload.get("effect_unknown") is True)):
            self.callback(payload)
            return
        if self.page == "task" and (stopped or code):
            self.mode = spec.DRY
            self.activate.set(False)
            self.render()
        if stopped:
            self.note("Vorgang gestoppt. Überprüfe vor dem Fortsetzen den aktuellen Zustand.",WARN)
            return
        if code:
            if self.operation == "dictate":
                reason = payload.get("error")
                if not isinstance(reason,str) or not reason.startswith("dictation_"):
                    reason = "dictation_failed"
                self.note(REASONS.get(reason,REASONS["dictation_failed"]), WARN)
                return
            lines = (parts["err"].strip() or raw).splitlines()
            message = lines[-1] if lines else f"{self.label} beendet  ·  Rückgabecode {code}"
            try:
                item = json.loads(message)
                if isinstance(item,dict):
                    message = str(item.get("reason") or item.get("error") or message)
            except json.JSONDecodeError:
                pass
            if self.operation == "windows" and payload.get("error"):
                message = str(payload["error"])
            if self.operation == "pilot" and payload.get("reason"):
                message = str(payload["reason"])
            self.note(REASONS.get(message, safe_log(message)),WARN)
            return
        self.callback(payload)

    def show_log(self):
        top = modal(self.root,"Letzte Ausgabe")
        box = tk.Text(top, font=self.t.f(13), bg=FIELD, fg=TEXT, wrap="word", height=20, width=80,
                      padx=self.d(16),pady=self.d(12),relief="flat",highlightthickness=0)
        box.pack(fill="both",expand=True,padx=self.d(15),pady=self.d(15))
        current = self.job
        def display():
            if self.job is not current and self.job is not None:
                return
            box.configure(state="normal")
            box.delete("1.0","end")
            box.insert("1.0",self.log or "Keine Ausgabe verfügbar.")
            box.see("end")
            box.configure(state="disabled")
            if current is not None and current is self.job:
                self.root.after(350, lambda: display() if top.winfo_exists() else None)
        display()
        line = tk.Frame(top,bg=BASE)
        line.pack(pady=(0,self.d(14)))
        Button(line,self.t,"Schließen",top.destroy).pack(side="right")
        if self.job:
            top.grab_release()
            def stop_here(*_):
                top.destroy()
                if self.job is current:
                    self.stop()
            top.bind("<Escape>",stop_here)
            Button(line,self.t,"Stopp",stop_here,kind="danger",icon="stop").pack(side="right",padx=self.d(10))
        center(top,self.root)
        box.focus_set()

    def stop(self):
        if self.page=="learn" and (self.search_after is not None or self.search_read is not None):
            self.cancel_search()
            self.show_entries([],self.query.get().strip(),"Suche gestoppt.")
            self.note("Suche gestoppt. Gib einen Namen ein oder wähle „Suchen“.")
        if self.job and not self.job.stopping:
            self.job.stop()
            self.state.configure(text="●   Stoppt",fg=WARN)
            self.note("Eigene Sitzung beenden …")

    def close(self):
        if self.job:
            self.closing = True
            self.stop()
        else:
            self.root.destroy()


def main(argv=None):
    if argv:
        print("skyuse studio  ·  Öffnet die lokale SkyUse-Oberfläche.")
        return 0 if list(argv) in (["--help"],["-h"]) else 2
    if tk is None:
        print("SkyUse Studio benötigt Tk für Python. Installiere Tk bzw. python3-tk.",file=sys.stderr)
        return 2
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError,OSError):
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError,OSError):
                pass
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"SkyUse Studio benötigt eine grafische Sitzung. {exc}",file=sys.stderr)
        return 2
    app = Studio(root)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        app.close()
        if app.job:
            root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
