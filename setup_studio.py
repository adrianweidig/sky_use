"""User-scoped SkyUse installer. The existing bootstrap owns every installation change."""
from __future__ import annotations

from pathlib import Path
from contextlib import nullcontext
import json
import shutil
import queue
import subprocess
import sys
import threading
import time

SOURCE = Path(__file__).resolve().parent
sys.path[:0] = [str(SOURCE), str(SOURCE / "scripts")]
import setup_downloads as downloads
from skydive_pipeline.studio_i18n import LANGUAGES, system_language

try:
    import tkinter as tk
    from tkinter import ttk
    from skydive_pipeline.studio_theme import (
        BASE, FIELD, GREEN, LINE, MUTED, PINK, SELECT, TEXT, WARN, Button, Card, Theme, rounded,
    )
except ImportError:
    tk = None

FLAGS = ["-I", "-B", "-X", "utf8"]
CLIENTS = {"codex":"Codex", "claude":"Claude Code", "hermes":"Hermes", "cline-cli":"Cline CLI"}
# Keep the two original indices independent of the order of Studio's other languages.
LANGUAGE_CODES = ("en", "de", *(code for code in LANGUAGES if code not in ("en", "de")))
# Child output never goes to a widget or a log file. Only known progress and error codes cross the queue.
ERRORS = {
    "redist": ("Windows could not install Microsoft Visual C++. Retry after checking permissions.",
               "Windows konnte Microsoft Visual C++ nicht installieren. Prüfe die Berechtigung und versuche es erneut."),
    "model": ("Speech model unavailable. Retry to finish Voice setup.",
              "Sprachmodell fehlt. Versuche es erneut, um Voice fertig einzurichten."),
    "busy": ("Finish active SkyUse sessions before updating.", "Beende aktive SkyUse-Sitzungen vor dem Update."),
    "managed": ("SkyUse is managed on this PC. Use the existing SkyUse updater. No second installation will be created.",
                "SkyUse wird auf diesem PC verwaltet. Nutze das vorhandene SkyUse-Setup. Eine zweite Installation ist gesperrt."),
    "rust": ("Install Rust and Cargo, then reopen this installer.",
             "Installiere Rust und Cargo und öffne das Setup erneut."),
    "permissions": ("Check write access to your user folder. Close SkyUse and try again.",
                    "Prüfe die Schreibrechte im Benutzerordner. Schließe SkyUse und versuche es erneut."),
    "space": ("Free up space in your user and temporary folders, then retry.",
              "Schaffe Platz im Benutzerordner und im temporären Verzeichnis und versuche es erneut."),
    "network": ("Check your network and package source, then try again.",
                "Prüfe die Netzwerkverbindung und die Paketquelle und versuche es erneut."),
    "package": ("Check Python package availability for this computer. Try 64-bit Python 3.13.",
                "Prüfe, ob die Python-Pakete für diesen Rechner verfügbar sind. Versuche Python 3.13 mit 64 Bit."),
    "local": ("A local change is protected. Review your existing SkyUse installation before retrying.",
              "Eine lokale Änderung ist geschützt. Prüfe vor dem nächsten Versuch die vorhandene SkyUse-Installation."),
    "client": ("Check the selected client CLIs and their existing registrations or deselect them.",
               "Prüfe die ausgewählten Client-CLIs und ihre vorhandenen Einträge oder wähle sie ab."),
    "shortcut": ("Check the existing shortcut or retry without creating one.",
                 "Prüfe die vorhandene Verknüpfung oder versuche es ohne Verknüpfung erneut."),
    "speech": ("Local speech libraries require Python 3.12 or 3.13.",
               "Die lokale Spracherkennung benötigt Python 3.12 oder 3.13."),
    "setup": ("Check the package and your Python installation, including pip and venv, then retry.",
              "Prüfe das Paket sowie deine Python-Installation einschließlich pip und venv und versuche es erneut."),
    "open": ("Studio could not be opened. Check the installed Python and Tk runtime.",
             "Studio konnte nicht geöffnet werden. Prüfe die installierte Python- und Tk-Laufzeit."),
}
STAGES = {
    "model": ("Preparing speech model", "Sprachmodell einrichten"),
    "redist": ("Installing Microsoft Visual C++", "Microsoft Visual C++ installieren"),
    "core": ("Preparing SkyUse", "SkyUse vorbereiten"),
    "packages": ("Installing Python packages", "Python-Pakete installieren"),
    "freefall": ("Setting up Freefall", "Freefall einrichten"),
    "shortcut": ("Creating your shortcut", "Verknüpfung erstellen"),
    "clients": ("Connecting selected clients", "Ausgewählte Clients verbinden"),
    "check": ("Checking the installed files", "Installierte Dateien prüfen"),
}


def language():
    # Setup never loads or saves Studio's user preference.
    code = system_language()
    return LANGUAGE_CODES.index(code) if code in LANGUAGE_CODES else 0


def translate(lang, en, de):
    if lang == 1:
        return de
    if not 2 <= lang < len(LANGUAGE_CODES):
        return en
    from skydive_pipeline.setup_translations import TRANSLATIONS
    return TRANSLATIONS.get(LANGUAGE_CODES[lang], {}).get(en) or en


def managed(layout):
    if not layout.WIN:
        return False
    for name in ("SkyUse/managed-install.json","SkydiveLocal/install.json"):
        try:
            (layout.BASE / name).lstat()
        except FileNotFoundError:
            continue
        except OSError:
            pass  # An unreadable marker must not permit a competing installation.
        return True
    return False


def managed_updater(layout):
    """Only update a recognized managed install through its own checked file plan."""
    if not managed(layout) or layout.MARKER.exists():
        return None
    script = SOURCE / "distribution/managed_install.ps1"
    receipt = layout.ROOT / "managed-install.json"
    try:
        if not script.is_file() or receipt.is_symlink() or receipt.stat().st_size > 4 * 1024**2:
            return None
        files = json.loads(receipt.read_text("utf-8-sig"))
        if not isinstance(files, dict) or not all(str(layout.ROOT / name) in files for name in
                ("scripts/skyuse_studio.py", "scripts/skytools.py", "scripts/skyuse_companion.py")):
            return None
    except (OSError, ValueError, RecursionError):
        return None
    return shutil.which("pwsh.exe")


def existing(layout):
    """Additive updates preserve the current interface and on-device speech."""
    if not (layout.ROOT / "scripts/skyuse_studio.py").is_file():
        return False, False
    from skyuse_profiles import voice_interface
    import skyuse_companion
    try:
        cfg = skyuse_companion.recorded(layout.ROOT)
    except (OSError, ValueError, RuntimeError, RecursionError):
        cfg = {}
    return not voice_interface(layout.ROOT), bool(cfg.get("enabled") and cfg.get("local_stt"))


def components(selected):
    studio, voice = selected.get("studio", True), selected.get("speech", False)
    if not (studio or voice or selected.get("plugin")):
        raise ValueError("empty")
    return ("voice" if studio else "voice-only") if voice else ("studio" if studio else "core")


def clients_for(selected):
    return [k for k in CLIENTS if selected.get("plugin", True) and selected.get(k)]


def command(layout, selected, version=sys.version_info[:2], bits64=sys.maxsize>2**32):
    python = Path(sys.executable)
    if layout.WIN and python.name.casefold() == "pythonw.exe":
        python = python.with_name("python.exe")
    args = [str(python), *FLAGS, str(SOURCE / "bootstrap.py"), "install"]
    if "studio" in selected:
        profile = components(selected)
        if profile in ("voice", "voice-only") and (not bits64 or version not in ((3,12),(3,13))):
            raise ValueError("speech")
        args += ["--profile", profile]
        if profile == "studio" and bits64 and selected.get("freefall"):
            args.append("--with-freefall")
        if profile != "core" and selected.get("shortcut"):
            args.append("--shortcut")
            if layout.WIN and selected["studio"] and selected.get("register_launcher"):
                args.append("--register-launcher")
        for client in clients_for(selected):
            args.extend(["--client",client])
        return args
    if bits64 and selected.get("freefall"):
        args.append("--with-freefall")
        if selected.get("speech") and version in ((3,12),(3,13)):
            args.append("--local-stt")
    if selected.get("shortcut"):
        args.append("--shortcut")
        if layout.WIN and selected.get("register_launcher"):
            args.append("--register-launcher")
    for client in CLIENTS:
        if selected.get(client):
            args.extend(["--client",client])
    return args


def installed(layout, *, voice=False, managed_install=False):
    home = layout.ROOT
    python = layout.PYTHON.with_name("pythonw.exe") if layout.WIN else layout.PYTHON
    script = home / "scripts/skyuse_studio.py"
    receipt = home / "managed-install.json" if managed_install else layout.MARKER
    if (home.resolve().is_relative_to(SOURCE) or not script.resolve().is_relative_to(home.resolve())
            or not all(p.is_file() for p in (receipt, python, script))):
        raise OSError("Incomplete installation")
    return [str(python), *FLAGS, str(script), *(["--listen"] if voice else [])]


def launch(layout, **options):
    subprocess.Popen(installed(layout, **options), cwd=layout.ROOT, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                     start_new_session=not layout.WIN,
                     creationflags=subprocess.CREATE_NO_WINDOW if layout.WIN else 0)


def problem(line):
    for code, hints in (
        ("space", ("no space left", "disk full", "winerror 112")),
        ("permissions", ("permission denied", "zugriff verweigert", "access is denied", "winerror 5]")),
        ("local", ("lokale änderung", "bereits anderweitig registriert")),
        ("network", ("connectionerror", "could not resolve", "timed out", "connection broken", "certificate_verify_failed")),
        ("speech", ("on-device speech needs",)),
        ("package", ("no matching distribution", "could not find a version", "requires-python")),
        ("rust", ("cargo fehlt", "linker \x60", "could not compile")),
        ("shortcut", ("studio launcher", "studio shortcut")),
        ("client", ("suchpfad", "hermes-konfiguration", "hermes-plugin", "mcp-eintrag")),
    ):
        if any(hint in line for hint in hints):
            return code
    return ""


def install(layout, selected, events, consent=None):
    """Run off the Tk thread. Neither pip output nor client diagnostics are retained."""
    try:
        if not isinstance(consent,downloads.Plan) or consent.selection != tuple(sorted(selected.items())):
            events.put(("error","setup"))
            return
        is_managed = managed(layout)
        if downloads.plan(selected,is_managed) != consent:
            events.put(("error","local"))
            return
        clients = clients_for(selected)
        guard = nullcontext(True)
        if is_managed:
            binary = managed_updater(layout)
            if not binary or not selected.get("studio") or not selected.get("plugin"):
                events.put(("error","managed"))
                return
            from skyuse_managed_update import idle_desktop
            guard = idle_desktop(layout.ROOT)
            argv = [binary, "-NoProfile", "-NonInteractive", "-File", str(SOURCE / "distribution/managed_install.ps1")]
            if selected.get("speech"):
                argv.append("-LocalSpeech")
            if selected.get("shortcut"):
                argv.append("-Shortcut")
        else:
            for key in clients:
                if not layout.client_path(key):
                    events.put(("error","client."+key))
                    return
            argv = command(layout,selected)
        stage, failure = "core", ""
        after_shortcut = "clients" if clients else "check"
        after_companion = "shortcut" if selected.get("shortcut") and components(selected)!="core" else after_shortcut
        with guard as idle:
            if not idle:
                events.put(("error","busy"))
                return
            if consent.redist:
                events.put(("stage","redist"))
                try:
                    downloads.install_vc(consent.redist)
                except (OSError,ValueError,subprocess.SubprocessError):
                    events.put(("error","redist"))
                    return
            with subprocess.Popen(argv, cwd=SOURCE, stdin=subprocess.DEVNULL, env=downloads.environment(),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              encoding="utf-8", errors="replace",
                              creationflags=subprocess.CREATE_NO_WINDOW if layout.WIN else 0) as child:
                for raw in child.stdout:
                    line = raw.casefold()
                    error = problem(line)
                    if error and (not failure or error in ("space","permissions","network")):
                        failure = error
                    previous = stage
                    if line.startswith("skyuse ") and "dateien aktualisiert" in line:
                        stage = "freefall" if "--with-freefall" in argv or selected.get("speech") else after_companion
                    elif line.startswith("skyuse ") and "+ freefall " in line:
                        stage = after_companion
                    elif line.startswith("{") and '"installed": true' in line:
                        stage = after_shortcut
                    elif stage == "core" and line.startswith(("collecting ","installing collected packages")):
                        stage = "packages"
                    if stage != previous:
                        events.put(("stage",stage))
                if child.wait():
                    default = {"clients":"client","shortcut":"shortcut","freefall":"package"}.get(stage,"setup")
                    events.put(("error",failure or default))
                    return
        if components(selected) == "core":
            if not all(p.is_file() for p in (layout.PYTHON,layout.MARKER,layout.ROOT / "scripts/skytools.py",
                                               layout.ROOT / "mcp.json")):
                raise OSError("Incomplete core")
        else:
            installed(layout, managed_install=is_managed)
            if selected.get("speech") and "studio" in selected:
                import skyuse_companion
                cfg = skyuse_companion.ready(layout.ROOT) or {}
                if not cfg.get("local_stt"):
                    events.put(("error","speech"))
                    return
                try:
                    downloads.ensure_speech(layout.ROOT,cfg,consent.model,events)
                except (OSError,ValueError,subprocess.SubprocessError):
                    events.put(("error","model"))
                    return
        events.put(("done",""))
    except (OSError,ValueError,RuntimeError,TypeError,KeyError,RecursionError,subprocess.SubprocessError):
        events.put(("error","setup"))


class Setup:
    def __init__(self, root, layout, lang=None):
        self.root, self.layout = root, layout
        self.lang = language() if lang is None else lang
        self.t = Theme(root)
        self.d = d = self.t.d
        self.full = sys.maxsize>2**32
        self.speech = self.full and sys.version_info[:2] in ((3,12),(3,13))
        self.managed = bool(managed_updater(layout))
        self.state = "managed" if managed(layout) and not self.managed else "choose"
        self.expanded = False
        supported = ("codex","hermes") if self.managed else CLIENTS
        self.detected = (() if self.state == "managed" else tuple(k for k in supported if layout.client_path(k)))
        self.keep_studio, self.keep_voice = existing(layout)
        defaults = dict(plugin=self.managed or len(self.detected)==1,
                        studio=self.managed or self.keep_studio or not self.keep_voice,
                        speech=self.keep_voice, shortcut=True, freefall=False)
        defaults.update({k:k in self.detected and (self.managed or len(self.detected)==1) for k in CLIENTS})
        self.choices = {k:tk.BooleanVar(root, value=v) for k,v in defaults.items()}
        if layout.WIN:
            self.choices["register_launcher"] = tk.BooleanVar(root, value=False)
        self.error, self.stage, self.events = "", "core", queue.SimpleQueue()
        root.title("SkyUse Setup")
        # Render the same program icon before Pillow is installed.
        try:
            icon = tk.PhotoImage(master=root, file=str(SOURCE / "docs/media/skyuse-icon.png"))
            root.iconphoto(True, icon, icon.subsample(2), icon.subsample(4))
        except tk.TclError:
            pass
        root.resizable(False,False)
        self.choice_height = 552
        w,h = d(672),d(663)
        root.geometry(f"{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h)//2-20)}")
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.bind("<Escape>",lambda e:self.back() if self.state=="review" else self.close())
        outer = tk.Frame(root,bg=BASE,padx=d(28),pady=d(23))
        outer.pack(fill="both",expand=True)
        self.header(outer)
        self.base = tk.Frame(outer,bg=BASE)
        self.base.pack(fill="both",expand=True)
        self.render()
        for key in ("plugin","studio","speech","shortcut",*CLIENTS):
            self.choices[key].trace_add("write",self.sync)

    def tr(self, en, de):
        return translate(self.lang, en, de)

    def close(self):
        if self.state == "busy":
            # The self-extracting parent must stay alive while bootstrap uses its files.
            self.root.iconify()
        else:
            self.root.destroy()

    def selection(self):
        return {k:v.get() for k,v in self.choices.items()}

    def sync(self,*_):
        if self.state != "choose":
            return
        selected = self.selection()
        plugin, studio, voice = (selected[k] for k in ("plugin", "studio", "speech"))
        for button in self.client_buttons:
            button.set_enabled(plugin and not self.managed)
        if self.expanded:
            self.shortcut_button.set_enabled(studio or voice)
            if self.layout.WIN and not self.managed:
                enable = selected["shortcut"] and studio
                if not enable and selected["register_launcher"]:
                    self.choices["register_launcher"].set(False)
                self.register_button.set_enabled(enable)
            if not self.managed:
                self.freefall_button.set_enabled(self.full and studio and not voice)
        valid = bool(studio or voice or plugin)
        message = self.note
        if self.managed and len(self.detected) != 2:
            valid = False
            message = self.tr(*ERRORS["client"])
        elif not valid:
            message = self.tr("Select at least one component.", "Wähle mindestens eine Komponente.")
        elif plugin and self.detected and not clients_for(selected):
            valid = False
            message = self.tr("Choose an agent for the plugin.", "Wähle einen Agenten für das Plugin.")
        elif voice and not self.speech:
            valid = False
            message = self.tr(*ERRORS["speech"])
        self.feedback.configure(text=message, fg=WARN if not valid or self.error else MUTED)
        self.action.set_enabled(valid)

    def advanced(self):
        self.expanded = not self.expanded
        self.render()
        self.toggle.focus_set()

    def card(self,height):
        card = Card(self.base,self.t,height,pad=18)
        card.pack(fill="x",pady=(0,self.d(14)))
        return card.body

    def header(self, parent):
        # Keep the native selector and its keyboard focus across page changes.
        t, d = self.t, self.d
        top = tk.Frame(parent,bg=BASE)
        top.pack(fill="x",pady=(0,d(23)))
        # The same paper plane as Studio, drawn at display resolution without Pillow.
        s = d(53)
        logo = tk.Canvas(top,width=s,height=s,bg=BASE,bd=0,highlightthickness=0)
        logo.pack(side="left",padx=(0,d(14)))
        rounded(logo,0,0,s,s,d(21),"#312944","#654265")
        for color,points in ((PINK,(39,118,207,45,117,213,108,151,169,83,94,134)),
                             ("#c5b8ff",(108,151,169,83,117,213))):
            logo.create_polygon(*(s*n/256 for n in points),fill=color)
        logo.create_oval(s*.21,s*.23,s*.30,s*.32,fill="#a5cbff",outline="")
        style = "Setup.TCombobox"
        t.choice_style(top, style, compact=True)
        names = tuple(LANGUAGES[code] for code in LANGUAGE_CODES)
        font = t.f(13)
        # The popup uses a Tk listbox outside the themed field.
        for option, value in (("background", FIELD), ("foreground", TEXT), ("font", font),
                              ("selectBackground", SELECT), ("selectForeground", PINK)):
            top.option_add("*TCombobox*Listbox." + option, value)
        width = max(font.measure(name) for name in names) + d(56)
        field = tk.Frame(top, bg=BASE, width=width, height=d(34))
        field.pack(side="right")
        self.language_box = ttk.Combobox(field, values=names, font=font, style=style, width=1,
                                         state="readonly", takefocus=True, exportselection=False)
        self.language_box.place(relwidth=1, relheight=1)
        self.language_box.bind("<<ComboboxSelected>>", self.select_language)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.language_box.bind(sequence, lambda _: "break")
        identity = tk.Frame(top,bg=BASE)
        identity.pack(fill="x")
        t.label(identity,"SkyUse",24,TEXT,True).pack(side="left")
        t.label(identity,"v"+str(self.layout.VERSION),12,MUTED).pack(side="left",padx=d(10),pady=(d(8),0))
        self.account = t.label(top, size=13, color=MUTED)
        self.account.pack(fill="x",pady=(d(3),0))

    def select_language(self, event):
        index = event.widget.current()
        if index >= 0 and index != self.lang:
            self.render(index)

    def render(self,lang=None):
        if lang is not None:
            self.lang = lang
        for child in self.base.winfo_children():
            child.destroy()
        d, tr = self.d, self.tr
        heights = {"choose":self.choice_height + (110 if self.expanded else 0),"done":407,"busy":419,"managed":380}
        if self.state=="review":
            heights["review"] = 464 + (60 if self.reviewed.model else 0) + (74 if self.reviewed.redist else 0)
        self.root.geometry(f"{d(672)}x{d(heights[self.state])}")
        self.language_box.current(self.lang)
        self.account.configure(text=tr("Only for this account","Nur für dein Benutzerkonto"))
        if self.state == "choose":
            self.options()
        elif self.state=="review":
            self.review()
        else:
            self.result()

    def options(self):
        t,d,tr = self.t,self.d,self.tr
        card = self.card(288)
        title = tr("Managed installation","Verwaltete Installation") if self.managed else tr("Installation options","Installation anpassen")
        t.label(card,title,17,TEXT,True).pack(fill="x")
        def component(key, title, caption, enabled=True):
            control = t.check(card, title, self.choices[key])
            control.pack(fill="x",pady=(d(12),d(2)))
            control.set_enabled(enabled)
            t.label(card,caption,12,MUTED,wraplength=d(538)).pack(anchor="w",padx=d(28))
            return control

        caption = (tr("Use SkyUse for computer control in the selected agents.",
                      "SkyUse übernimmt die Computersteuerung in den gewählten Agenten.") if self.detected else
                   tr("No supported CLI found. Setup creates mcp.json for manual import.",
                      "Keine unterstützte CLI gefunden. Das Setup erstellt mcp.json zum Importieren."))
        self.plugin_button = component("plugin",tr("Agent plugin","Agent-Plugin"), caption, not self.managed)
        row = tk.Frame(card,bg=card["bg"])
        row.pack(fill="x",padx=d(28),pady=(d(5),0))
        self.client_buttons = []
        for key in self.detected:
            button = t.check(row, CLIENTS[key], self.choices[key])
            button.pack(side="left",padx=(0,d(16)))
            self.client_buttons.append(button)
        self.studio_button = component("studio","SkyUse Studio",
            tr("Choose windows, run tasks and adjust settings.",
               "Fenster wählen, Aufgaben starten und Einstellungen ändern."), not (self.keep_studio or self.managed))
        self.speech_button = component("speech","SkyUse Voice",
            tr("Local speech recognition with a speech model and wake phrase.",
               "Lokale Spracherkennung mit Sprachmodell und Aktivierungswort.")
            if self.speech else tr(*ERRORS["speech"]), self.speech and not self.keep_voice)
        self.toggle = Button(self.base,t,("▾  " if self.expanded else "▸  ")+tr("Advanced","Erweitert"),
                             self.advanced,kind="link",height=32)
        self.toggle.pack(anchor="w")
        if self.expanded:
            shortcut = {"win32":tr("Add to Start menu","Zum Startmenü hinzufügen"),
                        "darwin":tr("Add to Applications","Zum Ordner „Programme“ hinzufügen")}.get(sys.platform,
                        tr("Add to application menu","Zum Anwendungsmenü hinzufügen"))
            self.shortcut_button = t.check(self.base,shortcut,self.choices["shortcut"])
            self.shortcut_button.pack(anchor="w",pady=d(4))
            if self.layout.WIN and not self.managed:
                self.register_button = t.check(self.base,tr("List the shortcut in Windows Installed apps",
                                    "Studio unter „Installierte Apps“ anzeigen"),self.choices["register_launcher"])
                self.register_button.pack(anchor="w",pady=d(4))
            if not self.managed:
                self.freefall_button = t.check(self.base,tr("Freefall for desktop tasks (included with Voice)",
                                        "Freefall für Desktop-Aufgaben (bei Voice enthalten)"),self.choices["freefall"])
                self.freefall_button.pack(anchor="w",pady=d(4))
        self.note = (tr("Managed update. Existing integrations and settings are kept.",
                        "Verwaltetes Update. Bestehende Integrationen und Einstellungen bleiben erhalten.")
                     if self.managed else tr("Review downloads before installing. Updates keep your components.",
                                             "Im nächsten Schritt prüfst du die Downloads. Updates behalten deine Komponenten."))
        if sys.platform != "win32":
            self.note += tr(" Requires Rust and Cargo."," Rust und Cargo erforderlich.")
        if self.error:
            key,_,client = self.error.partition(".")
            self.note = (CLIENTS[client]+"\n" if client else "") + tr(*ERRORS[key])
        self.feedback = t.label(self.base,"",13,MUTED,wraplength=d(610))
        self.feedback.pack(fill="x",pady=(d(6),0))
        caption = tr("Next","Weiter")
        self.action = Button(self.base,t,tr("Retry","Erneut versuchen") if self.error else caption,
                             self.begin,kind="primary",icon="arrow",height=44,size=14)
        self.action.pack(side="right",anchor="s")
        Button(self.base,t,tr("Cancel","Abbrechen"),self.close,kind="link",height=44
               ).pack(side="right",anchor="s",padx=d(10))
        self.sync()

    def result(self):
        t,d,tr = self.t,self.d,self.tr
        busy, done = self.state=="busy", self.state=="done"
        card = self.card(227 if busy else 212 if done else 185)
        title = (tr("Installing SkyUse","SkyUse wird installiert") if busy else
                 tr("SkyUse is ready","SkyUse ist bereit") if done else tr("Managed installation","Verwaltete Installation"))
        t.label(card,title,23,TEXT,True).pack(fill="x",pady=(d(20),d(16)))
        if busy:
            line = tk.Frame(card,bg=card["bg"])
            line.pack(fill="x")
            self.clock = t.label(line,"",13,MUTED)
            self.clock.pack(side="right")
            self.progress = t.label(line,"",15,PINK,True)
            self.progress.pack(side="left")
            ttk.Style(self.root).configure("Setup.Horizontal.TProgressbar",background=PINK,troughcolor=LINE,
                                           bordercolor=LINE,lightcolor=PINK,darkcolor=PINK)
            bar = ttk.Progressbar(card,mode="indeterminate",style="Setup.Horizontal.TProgressbar")
            bar.pack(fill="x",pady=d(23))
            bar.start(16)
            self.tick()
            note = tr("The window can be minimized. Keep setup running until all packages are installed.",
                      "Du kannst das Fenster minimieren. Lass das Setup laufen, bis alle Pakete installiert sind.")
        elif done:
            selected = self.selection()
            names = [CLIENTS[k] for k in clients_for(selected)]
            if selected["plugin"] and not names:
                names.append("MCP")
            names += [label for key,label in (("studio","Studio"),("speech","Voice")) if selected[key]]
            t.label(card,", ".join(names),15,GREEN,True,wraplength=d(555)).pack(fill="x",pady=(0,d(14)))
            note = (tr("Restart connected agents to load SkyUse.", "Starte verbundene Agenten neu, um SkyUse zu laden.")
                    if selected["plugin"] else tr("Installed for this account","Für dein Benutzerkonto installiert"))
            if selected["plugin"] and not clients_for(selected):
                note = str(self.layout.ROOT / "mcp.json")
            if self.error:
                note = tr(*ERRORS[self.error])
        else:
            note = tr(*ERRORS["managed"])
        t.label(card,note,14,WARN if self.error else MUTED,wraplength=d(525)).pack(fill="x")
        if done:
            if selected["studio"]:
                Button(self.base,t,tr("Open Studio","Studio öffnen"),self.open,kind="primary",icon="arrow",height=44
                       ).pack(side="right",anchor="s")
            if selected["speech"]:
                Button(self.base,t,tr("Open Voice","Voice öffnen"),lambda:self.open(voice=True),
                       kind="" if selected["studio"] else "primary",icon="mic",height=44
                       ).pack(side="right",anchor="s",padx=d(6))
        Button(self.base,t,tr("Minimize","Minimieren") if busy else tr("Close","Schließen"),self.close,
               kind="link",height=44).pack(side="right",anchor="s",padx=d(10))

    def begin(self):
        if self.state != "choose" or not self.action.enabled:
            return
        self.reviewed = downloads.plan(self.selection(),self.managed)
        self.state = "review"
        self.render()

    def back(self):
        if self.state == "review":
            self.state, self.reviewed = "choose", None
            self.render()

    def review(self):
        t,d,tr = self.t,self.d,self.tr
        plan = self.reviewed
        selected = dict(plan.selection)
        groups = [CLIENTS[k] for k in clients_for(selected)]
        if selected["plugin"] and not groups:
            groups.append("MCP")
        groups += [name for key,name in (("studio","Studio"),("speech","Voice")) if selected[key]]
        if selected.get("freefall") and not selected["speech"] and selected["studio"]:
            groups.append("Freefall")
        card = self.card(194 + (60 if plan.model else 0) + (74 if plan.redist else 0))
        t.label(card,tr("Review downloads","Downloads prüfen"),18,TEXT,True).pack(fill="x")
        t.label(card,", ".join(groups),13,MUTED,wraplength=d(552)).pack(fill="x",pady=(d(4),d(12)))
        def group(name,detail):
            t.label(card,name,14,TEXT,True).pack(fill="x",pady=(d(4),d(2)))
            t.label(card,detail,13,MUTED,wraplength=d(551)).pack(fill="x",pady=(0,d(9)))
        group(tr("Python packages from PyPI","Python-Pakete von PyPI"),plan.packages+
              tr(" and required dependencies"," und benötigte Abhängigkeiten"))
        if plan.model:
            group(tr("Speech model from Hugging Face","Sprachmodell von Hugging Face"),downloads.MODELS[plan.model])
        if plan.redist:
            group("Microsoft Visual C++  ("+plan.redist+")",
                  tr("Windows may ask for administrator approval.","Windows kann die Zustimmung eines Administrators anfordern."))
        t.label(self.base,tr("Only missing or outdated files will be downloaded. Go back to change your selection.",
                             "SkyUse lädt nur fehlende oder veraltete Dateien. Mit Zurück änderst du die Auswahl."),
                13,MUTED,wraplength=d(578)).pack(fill="x")
        self.action = Button(self.base,t,tr("Allow downloads and install","Downloads erlauben und installieren"),
                             self.confirm,kind="primary",height=44,size=14)
        self.action.pack(side="right",anchor="s")
        Button(self.base,t,tr("Back","Zurück"),self.back,kind="link",height=44
               ).pack(side="right",anchor="s",padx=d(10))
        Button(self.base,t,tr("Cancel","Abbrechen"),self.close,kind="link",height=44
               ).pack(side="left",anchor="s")

    def confirm(self):
        if self.state!="review":
            return
        selected = self.selection()
        if self.reviewed.selection != tuple(sorted(selected.items())):
            self.back()
            return
        self.percent = None
        self.state, self.stage, self.error = "busy","core",""
        self.started = time.monotonic()
        self.render()
        threading.Thread(target=install,args=(self.layout,selected,self.events,self.reviewed),daemon=True).start()
        self.root.after(100,self.poll)

    def tick(self):
        elapsed = int(time.monotonic()-self.started)
        percent = getattr(self,"percent",None)
        self.progress.config(text=self.tr(*STAGES[self.stage])+(f"  {percent} %" if percent is not None else ""))
        self.clock.config(text=f"{elapsed//60:02d}:{elapsed%60:02d}")

    def poll(self):
        while not self.events.empty():
            kind,value = self.events.get()
            if kind=="percent":
                self.percent = value
                continue
            if kind=="stage":
                self.percent = None
                self.stage = value
                continue
            self.state = "done" if kind=="done" else "managed" if value=="managed" else "choose"
            self.error = "" if self.state!="choose" else value
            self.render()
            return
        self.tick()
        self.root.after(150,self.poll)

    def open(self, voice=False):
        if self.state=="done" and self.choices["speech" if voice else "studio"].get():
            if managed(self.layout) != self.managed:
                self.state = "managed"
                self.render()
                return
            try:
                launch(self.layout, voice=voice, managed_install=self.managed)
                self.root.destroy()
            except (OSError,ValueError,subprocess.SubprocessError):
                self.error = "open"
                self.render()


def main():
    lang = language()
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError,OSError):
            pass
    if tk is None:
        print(translate(lang,"Install Python with Tk.","Installiere Python mit Tk."),file=sys.stderr)
        return 2
    try:
        root = tk.Tk()
    except tk.TclError:
        print(translate(lang,"A graphical desktop is required.","Ein grafischer Desktop ist erforderlich."),file=sys.stderr)
        return 2
    try:
        import bootstrap
    except (ImportError,OSError,RuntimeError):
        from tkinter import messagebox
        root.withdraw()
        messagebox.showerror("SkyUse Studio",translate(lang,*ERRORS["setup"]))
        root.destroy()
        return 2
    Setup(root,bootstrap,lang)
    root.mainloop()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
