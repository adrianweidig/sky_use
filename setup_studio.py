"""User-scoped SkyUse installer. The existing bootstrap owns every installation change."""
from __future__ import annotations

from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

SOURCE = Path(__file__).resolve().parent
sys.path[:0] = [str(SOURCE), str(SOURCE / "scripts")]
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
CLIENTS = {"codex":"Codex", "claude":"Claude Code", "hermes":"Hermes"}
# Keep the two original indices independent of the order of Studio's other languages.
LANGUAGE_CODES = ("en", "de", *(code for code in LANGUAGES if code not in ("en", "de")))
# Child output never goes to a widget or a log file. Only known progress and error codes cross the queue.
ERRORS = {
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
    "core": ("Preparing SkyUse Studio", "SkyUse Studio vorbereiten"),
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


def command(layout, selected, version=sys.version_info[:2], bits64=sys.maxsize>2**32):
    python = Path(sys.executable)
    if layout.WIN and python.name.casefold() == "pythonw.exe":
        python = python.with_name("python.exe")
    args = [str(python), *FLAGS, str(SOURCE / "bootstrap.py"), "install"]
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


def installed(layout):
    home = layout.ROOT
    python = layout.PYTHON.with_name("pythonw.exe") if layout.WIN else layout.PYTHON
    script = home / "scripts/skyuse_studio.py"
    if (home.resolve().is_relative_to(SOURCE) or not script.resolve().is_relative_to(home.resolve())
            or not all(p.is_file() for p in (layout.MARKER, python, script))):
        raise OSError("Incomplete installation")
    return [str(python), *FLAGS, str(script)]


def launch(layout):
    subprocess.Popen(installed(layout), cwd=layout.ROOT, stdin=subprocess.DEVNULL,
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


def install(layout, selected, events):
    """Run off the Tk thread. Neither pip output nor client diagnostics are retained."""
    try:
        if managed(layout):
            events.put(("error","managed"))
            return
        clients = [key for key in CLIENTS if selected.get(key)]
        for key in clients:
            if not layout.client_path(key):
                events.put(("error","client."+key))
                return
        stage, failure = "core", ""
        after_shortcut = "clients" if clients else "check"
        after_companion = "shortcut" if selected.get("shortcut") else after_shortcut
        with subprocess.Popen(command(layout,selected), cwd=SOURCE, stdin=subprocess.DEVNULL,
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
                    stage = "freefall" if selected.get("freefall") else after_companion
                elif line.startswith("skyuse + freefall "):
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
        installed(layout)
        events.put(("done",""))
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        events.put(("error","setup"))


class Setup:
    def __init__(self, root, layout, lang=None):
        self.root, self.layout = root, layout
        self.lang = language() if lang is None else lang
        self.t = Theme(root)
        self.d = d = self.t.d
        self.full = sys.maxsize>2**32
        self.speech = self.full and sys.version_info[:2] in ((3,12),(3,13))
        self.choices = {name:tk.BooleanVar(root, value=default) for name,default in
                        [("shortcut",True),("freefall",self.full),("speech",False),*[(k,False) for k in CLIENTS]]}
        if layout.WIN:
            self.choices["register_launcher"] = tk.BooleanVar(root, value=False)
        self.state = "managed" if managed(layout) else "choose"
        self.error, self.stage, self.events = "", "core", queue.SimpleQueue()
        root.title("SkyUse Studio · Setup")
        # Render the same program icon before Pillow is installed.
        try:
            icon = tk.PhotoImage(master=root, file=str(SOURCE / "docs/media/skyuse-icon.png"))
            root.iconphoto(True, icon, icon.subsample(2), icon.subsample(4))
        except tk.TclError:
            pass
        root.resizable(False,False)
        self.choice_height = 620 if layout.WIN else 580
        w,h = d(672),d(self.choice_height)
        root.geometry(f"{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h)//2-20)}")
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.bind("<Escape>",lambda e:self.close())
        outer = tk.Frame(root,bg=BASE,padx=d(28),pady=d(23))
        outer.pack(fill="both",expand=True)
        self.header(outer)
        self.base = tk.Frame(outer,bg=BASE)
        self.base.pack(fill="both",expand=True)
        self.choices["freefall"].trace_add("write",self.sync)
        if layout.WIN:
            self.choices["shortcut"].trace_add("write", self.sync)
        self.render()

    def tr(self, en, de):
        return translate(self.lang, en, de)

    def close(self):
        if self.state == "busy":
            # The self-extracting parent must stay alive while bootstrap uses its files.
            self.root.iconify()
        else:
            self.root.destroy()

    def sync(self,*_):
        active = self.speech and self.choices["freefall"].get()
        if not active:
            self.choices["speech"].set(False)
        if self.state == "choose":
            self.speech_button.set_enabled(active)
            if self.layout.WIN:
                enabled = self.choices["shortcut"].get()
                if not enabled:
                    self.choices["register_launcher"].set(False)
                self.register_button.set_enabled(enabled)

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
        t.label(top,"SkyUse Studio",24,TEXT,True).pack(fill="x")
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
        heights = {"choose":self.choice_height,"done":407,"busy":419,"managed":380}
        self.root.geometry(f"{d(672)}x{d(heights[self.state])}")
        self.language_box.current(self.lang)
        self.account.configure(text=f"{self.layout.VERSION}   ·   "+tr("Only for this account","Nur für dein Benutzerkonto"))
        if self.state == "choose":
            self.options()
        else:
            self.result()

    def options(self):
        t,d,tr = self.t,self.d,self.tr
        card = self.card(247 if self.layout.WIN else 207)
        t.label(card,tr("Installation options","Installation anpassen"),17,TEXT,True).pack(fill="x")
        t.label(card,tr("Studio and the local app index are included.","Studio und der lokale App-Index sind enthalten."),
                13,MUTED).pack(fill="x",pady=(d(5),d(16)))
        shortcut = {"win32":tr("Add to Start menu","Zum Startmenü hinzufügen"),
                    "darwin":tr("Add to Applications","Zum Ordner „Programme“ hinzufügen")}.get(sys.platform,
                    tr("Add to application menu","Zum Anwendungsmenü hinzufügen"))
        freefall = tr("Freefall for desktop tasks and voice","Freefall für Desktop-Aufgaben und Sprache")
        if not self.full:
            freefall += tr("  ·  64-bit Python required","  ·  benötigt 64-Bit-Python")
        speech = tr("Local speech libraries","Lokale Spracherkennung")
        speech += tr("  ·  runtime only, no models","  ·  nur Laufzeit, ohne Modelle") if self.speech else "  ·  Python 3.12 / 3.13"
        rows = [("shortcut",shortcut),("freefall",freefall),("speech",speech)]
        if self.layout.WIN:
            rows.insert(1, ("register_launcher", tr("List the shortcut in Windows Installed apps",
                                                    "Verknüpfung unter „Installierte Apps“ anzeigen")))
        for key,text in rows:
            button = t.check(card,text,self.choices[key])
            button.pack(fill="x",pady=d(6))
            if key == "register_launcher":
                self.register_button = button
            if key == "freefall":
                button.set_enabled(self.full)
            if key == "speech":
                self.speech_button = button
        self.sync()
        card = self.card(117)
        t.label(card,tr("Connect clients","Clients verbinden"),16,TEXT,True).pack(fill="x")
        t.label(card,tr("Optional. Each selected client needs its command-line tool.",
                        "Optional. Die Kommandozeilenprogramme müssen bereits installiert sein."),13,MUTED
                ).pack(fill="x",pady=(d(5),d(12)))
        for key,label in CLIENTS.items():
            t.check(card,label,self.choices[key]).pack(side="left",padx=(0,d(36)))
        note = tr("Downloads Python packages. Updates keep existing components.",
                  "Lädt Python-Pakete herunter. Updates behalten aktive Komponenten.")
        if sys.platform != "win32":
            note += tr(" Requires Rust and Cargo."," Rust und Cargo erforderlich.")
        if self.error:
            key,_,client = self.error.partition(".")
            note = (CLIENTS[client]+"  ·  " if client else "") + tr(*ERRORS[key])
        t.label(self.base,note,13,WARN if self.error else MUTED,wraplength=d(610)
                ).pack(fill="x",pady=(d(2),0))
        self.action = Button(self.base,t,tr("Retry","Erneut versuchen") if self.error else tr("Install","Installieren"),
                             self.begin,kind="primary",icon="arrow",height=44,size=14)
        self.action.pack(side="right",anchor="s")
        Button(self.base,t,tr("Cancel","Abbrechen"),self.close,kind="link",height=44
               ).pack(side="right",anchor="s",padx=d(10))

    def result(self):
        t,d,tr = self.t,self.d,self.tr
        busy, done = self.state=="busy", self.state=="done"
        card = self.card(227 if busy else 212 if done else 185)
        title = (tr("Installing SkyUse","SkyUse wird installiert") if busy else
                 tr("Studio is ready","Studio ist bereit") if done else tr("Managed installation","Verwaltete Installation"))
        t.label(card,title,23,TEXT,True).pack(fill="x",pady=(d(20),d(16)))
        if busy:
            self.progress = t.label(card,"",15,PINK,True)
            self.progress.pack(fill="x")
            ttk.Style(self.root).configure("Setup.Horizontal.TProgressbar",background=PINK,troughcolor=LINE,
                                           bordercolor=LINE,lightcolor=PINK,darkcolor=PINK)
            bar = ttk.Progressbar(card,mode="indeterminate",style="Setup.Horizontal.TProgressbar")
            bar.pack(fill="x",pady=d(23))
            bar.start(16)
            self.tick()
            note = tr("The window can be minimized. Keep setup running until all packages are installed.",
                      "Du kannst das Fenster minimieren. Lass das Setup laufen, bis alle Pakete installiert sind.")
        elif done:
            t.label(card,tr("Installed for this account","Für dein Benutzerkonto installiert"),15,GREEN,True
                    ).pack(fill="x",pady=(0,d(18)))
            note = tr("Open Studio to set up a task. Reopen connected clients to load new tools.",
                      "Öffne Studio für deine erste Aufgabe. Verbundene Clients laden neue Werkzeuge beim nächsten Start.")
            if self.error:
                note = tr(*ERRORS[self.error])
        else:
            note = tr(*ERRORS["managed"])
        t.label(card,note,14,WARN if self.error else MUTED,wraplength=d(525)).pack(fill="x")
        if done:
            Button(self.base,t,tr("Open Studio","Studio öffnen"),self.open,kind="primary",icon="arrow",height=44
                   ).pack(side="right",anchor="s")
        Button(self.base,t,tr("Minimize","Minimieren") if busy else tr("Close","Schließen"),self.close,
               kind="link",height=44).pack(side="right",anchor="s",padx=d(10))

    def begin(self):
        if self.state != "choose":
            return
        selected = {name:var.get() for name,var in self.choices.items()}
        self.state, self.stage, self.error = "busy","core",""
        self.started = time.monotonic()
        self.render()
        threading.Thread(target=install,args=(self.layout,selected,self.events),daemon=True).start()
        self.root.after(100,self.poll)

    def tick(self):
        elapsed = int(time.monotonic()-self.started)
        self.progress.config(text=f"{self.tr(*STAGES[self.stage])}   ·   {elapsed//60:02d}:{elapsed%60:02d}")

    def poll(self):
        while not self.events.empty():
            kind,value = self.events.get()
            if kind=="stage":
                self.stage = value
                continue
            self.state = "done" if kind=="done" else "managed" if value=="managed" else "choose"
            self.error = "" if self.state!="choose" else value
            self.render()
            return
        self.tick()
        self.root.after(150,self.poll)

    def open(self):
        if self.state=="done":
            if managed(self.layout):
                self.state = "managed"
                self.render()
                return
            try:
                launch(self.layout)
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
