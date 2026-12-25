"""A user-started, local-only Live session. No capture or audio in Studio."""
from __future__ import annotations

import json
import re
import tkinter as tk
from tkinter import simpledialog

from . import studio_commands as spec
from .studio_i18n import language, tr
from .studio_picker import Picker
from .studio_theme import BLUE, GREEN, MUTED, PINK, TEXT, WARN, Button


def request_text(value: str) -> str:
    if len(value) > 1024 or not value.isprintable():
        raise ValueError(tr("Nutze eine Zeile mit höchstens 1024 Zeichen.",
                            "Use a single line of up to 1,024 characters."))
    return value.strip()


def live_plan(*, platform, companion, window, size, region, text="", activate=False,
              apply=False, mic=False, stt="", provider="", decider="local", watch=""):
    """Build the exact scope shown in the confirmation. Never import Pilot grants."""
    if not spec.supports_pilot(platform):
        raise ValueError(tr("Live benötigt Windows, macOS oder X11.",
                            "Live requires Windows, macOS or X11."))
    token = window.get("window", "")
    if not isinstance(token, str) or not re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}", token):
        raise ValueError(tr("Wähle zuerst ein Fenster und einen Ausschnitt.",
                            "Choose a window and region first."))
    x, y, w, h = spec.validate_region(region, size)
    args = ["live", "--window", token, "--region", *map(str, region), "--share-window",
            "--stdio", "--lang", language(), "--seconds", "600", "--fps", "8"]
    text = request_text(text)
    if text:
        args += ["--text", spec.clean(text, tr("Auftrag", "Task"))]
    provider, decider = provider.strip(), decider.strip()
    if decider not in ("local", "skyuse"):
        raise ValueError(tr("Für Live unter „Verbindung“ local oder skyuse wählen.",
                            "For Live, select local or skyuse in Connection."))
    args += ["--decider", decider]
    if provider:
        vendor, _, name = spec.model(provider, tr("Planer", "Planner")).partition(":")
        if (vendor not in ("ollama", "vllm", "lmstudio", "omlx", "openai-compatible")
                or not name or name.startswith(":")):
            raise ValueError(tr("Live nutzt nur lokale Planer. Prüfe „Verbindung“ oder lass das Feld leer.",
                                "Live uses local planners only. Check Connection or leave the planner blank."))
        if not companion.get("enabled"):
            raise ValueError(tr("Für den Planer zuerst Freefall unter „Verbindung“ einrichten.",
                                "Set up Freefall in Connection before using a planner."))
        args += ["--provider", provider]
    name = " ".join(str(window.get("app") or "App").split())[:80]
    notes = [
        tr("SkyUse erfasst das Fenster „{name}“ lokal für bis zu 10 Minuten. "
           "Nur der Ausschnitt {w} × {h} ab ({x}, {y}) wird ausgewertet.",
           "SkyUse captures the “{name}” window locally for up to 10 minutes. "
           "Only the {w} × {h} region at ({x}, {y}) is analyzed.")
        .format(name=name, w=w, h=h, x=x, y=y),
        tr("Planer", "Planner") + " · " + (provider or tr("Direktbefehle", "Direct commands"))
        + "\n" + tr("Entscheidung", "Decision") + " · " + decider,
    ]
    if apply:
        args.append("--apply")
        notes.append(tr("Maus und Tastatur sind für diesen und weitere Aufträge der Sitzung freigegeben. "
                        "Die Bildsuche nutzt nur den Ausschnitt. Tasten gehen an das fokussierte Feld im gewählten Fenster.",
                        "Mouse and keyboard input is enabled for this task and all follow-ups in this session. "
                        "Image search uses only the region. Keys go to the focused field in the selected window."))
    else:
        notes.append(tr("Nur Hinweise. Du steuerst Maus und Tastatur selbst.",
                        "Guidance only. You control the mouse and keyboard."))
    if activate:
        args.append("--activate")
        if platform == "win32":
            args.append("--report-owner")
        notes.append(tr("SkyUse darf das Fenster auch bei Folgeaufträgen in den Vordergrund holen.",
                        "SkyUse may bring this window to the front, including for follow-ups."))
    if mic:
        if not companion.get("enabled") or not companion.get("local_stt") or stt not in spec.BUNDLED_STT:
            raise ValueError(tr("Richte zuerst die lokale Spracherkennung und ein Modell unter „Verbindung“ ein.",
                                "Set up local speech recognition and a model in Connection first."))
        args += ["--mic", "--stt", stt]
        notes.append(tr("SkyUse hört im Vordergrund in einzelnen Abschnitten zu. "
                        "Bei lokaler Erkennung mit {stt} und während Aufgaben pausiert das Mikrofon. "
                        "Beginne mit „SkyUse“. Zum Beenden jederzeit Esc oder beim Zuhören „Stopp“.",
                        "SkyUse listens in short intervals while the target is in front. "
                        "The microphone pauses during local recognition with {stt} and while tasks run. "
                        "Start with “SkyUse”. Press Esc anytime or say “Stop” while listening.").format(stt=stt))
    else:
        notes.append(tr("Das Mikrofon bleibt aus.", "The microphone stays off."))
    if watch:
        if not watch.isprintable() or len(watch) > 250:
            raise ValueError(tr("Der Prüfschritt darf höchstens 250 Zeichen in einer Zeile enthalten.",
                                "The step to assess must fit on one line of up to 250 characters."))
        args += ["--watch", spec.clean(watch, tr("Prüfschritt", "Step to assess"))]
        notes.append(tr("Lokale Bildanalyse für „{step}“. Der lokale SkyUse-Dienst erhält fortlaufend "
                        "Bilder aus dem Ausschnitt. Empfehlungen führen keine Eingaben aus.",
                        "Local image analysis for “{step}”. The local SkyUse service receives images "
                        "from the region throughout the session. Advice never triggers input.").format(step=watch))
    return spec.Plan(tuple(args), "\n\n".join(notes))


def status_text(status):
    return {
        "ready": tr("Bereit für einen Auftrag", "Ready for a request"),
        "listening": tr("Mikrofon aktiv", "Microphone on"),
        "working": tr("Auftrag wird geprüft", "Checking the request"),
        "tracking": tr("Ausschnitt wird beobachtet", "Watching the region"),
        "found": tr("Ziel gefunden", "Target found"),
        "ambiguous": tr("Mehrere Treffer", "Multiple matches"),
        "searching": tr("Ziel wird gesucht", "Looking for the target"),
        "guided": tr("Hinweis eingeblendet", "Hint shown"),
        "applied": tr("Eingabe ausgeführt", "Input sent"),
        "unverified": tr("Ergebnis nicht bestätigt", "Result unverified"),
        "verified": tr("Ergebnis bestätigt", "Result verified"),
        "needs_input": tr("Prüfe das Zielfenster", "Check the target window"),
        "busy": tr("Noch beschäftigt. Bitte kurz warten.", "Still busy. Please wait."),
        "idle": tr("Bereit für den nächsten Auftrag", "Ready for the next request"),
        "paused": tr("Fokus verloren · pausiert", "Focus lost · paused"),
        "activating": tr("Fenster aktivieren …", "Bringing window to front…"),
        "stopped": tr("Sitzung beendet", "Session ended"),
        "error": tr("Live unterbrochen", "Live interrupted"),
    }.get(status)


class Live:
    def __init__(self, studio):
        self.s = studio
        self.window, self.size, self.region = {}, (), ()
        self.activate, self.apply, self.mic = (tk.BooleanVar(studio.root) for _ in range(3))
        self.open_live = tk.BooleanVar(studio.root, value=studio.page == "live")
        self.compact, self.bar = tk.BooleanVar(studio.root), None
        self.phone = None
        self.text = tk.StringVar(studio.root)
        self.reset()

    def reset(self):
        self.close_phone()
        if self.bar:
            self.bar.dismiss()
        for flag in (self.activate, self.apply, self.mic, self.compact):
            flag.set(False)
        self.ready = self.pending = self.paused = self.listening = False
        self.sent_text = ""
        self.tail = ""
        self.watch = ""

    def render(self):
        s = self.s
        t, d = s.t, s.d
        if not spec.supports_pilot(s.platform):
            card = s.card(146)
            t.label(card, tr("Unter Wayland nicht verfügbar", "Unavailable under Wayland"),
                    17, TEXT, True).pack(fill="x")
            t.label(card, tr("Live benötigt Windows, macOS oder eine X11-Sitzung.",
                             "Live requires Windows, macOS or an X11 session."), 14, MUTED).pack(fill="x", pady=d(12))
            Button(card, t, tr("Zur Aufgabe", "Go to task"), lambda: s.go("task"), icon="arrow").pack(anchor="w")
            return
        self.locked = []
        card = s.card(177)
        row = s.row(card, 38, 8)
        t.label(row, tr("Freigaben", "Permissions"), 17, bold=True).pack(side="left")
        choose = Button(row, t, tr("Fenster wählen", "Choose window"), self.choose, icon="window")
        choose.pack(side="right")
        self.locked.append(choose)
        watch = Button(row, t, tr("Bildanalyse gewählt", "Image analysis selected") if self.watch else
                       tr("Bildanalyse …", "Image analysis…"), self.assessment, kind="link", height=34)
        watch.pack(side="right", padx=d(12))
        if s.local_planner:
            watch.set_enabled(False)
        else:
            self.locked.append(watch)
        label = tr("Noch kein Bereich ausgewählt", "No region selected")
        if self.window:
            x, y, w, h = self.region
            label = f"{(self.window.get('app') or 'App')[:36]}   ·   {w} × {h}   ·   ({x}, {y})"
        t.label(card, label, 14, BLUE if self.window else MUTED).pack(fill="x")
        row = s.row(card, 43)
        for flag, title in ((self.activate, tr("Fenster aktivieren", "Bring to front")),
                            (self.mic, tr("Mikrofon", "Microphone")),
                            (self.apply, tr("Maus und Tastatur", "Mouse and keyboard"))):
            option = t.check(row, title, flag)
            option.pack(side="left", padx=(0,d(23)))
            self.locked.append(option)
        t.label(card, tr("Ohne Freigaben siehst du nur Hinweise im gewählten Bereich. Laufzeit bis zu 10 Minuten.",
                         "By default you only see hints in the selected region. Sessions last up to 10 minutes."),
                13, MUTED).pack(fill="x")
        card = s.card(195)
        row = s.row(card, 31, 11)
        t.label(row, tr("Auftrag und Folgefragen", "Requests and follow-ups"), 17, bold=True).pack(side="left")
        example = Button(row, t, tr("Beispiel einsetzen", "Insert example"), self.example, kind="link", height=30)
        example.pack(side="right")
        self.bar_toggle = t.check(row, tr("Schwebende Leiste", "Floating bar"), self.compact)
        self.bar_toggle.command = self.toggle_bar
        self.bar_toggle.pack(side="right", padx=d(12))
        self.entry = t.entry(card, self.text)
        self.entry.pack(fill="x", ipady=d(10))
        self.entry.bind("<Return>", self.submit)
        t.label(card, tr("Optional. Beginne mit „SkyUse“. Esc beendet die Sitzung, beim Zuhören auch „Stopp“.",
                         "Optional. Start with “SkyUse”. Press Esc anytime or say “Stop” while listening."),
                13, MUTED).pack(fill="x", pady=(d(11), d(5)))
        row = s.row(card, 33)
        if s.local_planner:
            settings = s.planner_row(row)
        else:
            provider = s.provider.get().strip() or tr("Direktbefehle", "Direct commands")
            t.label(row, tr("Lokal", "Local") + "  ·  " + provider[:30] + "  ·  " + s.decider.get()[:16],
                    13, BLUE).pack(side="left")
            settings = Button(row, t, tr("Verbindung ändern", "Change connection"), lambda: s.go("settings"),
                              kind="link", height=30)
            settings.pack(side="right")
        self.locked.append(settings)
        card = s.card(133, bottom=0)
        row = s.row(card, 42, 6)
        self.action = Button(row, t, tr("Live starten", "Start Live"), self.submit,
                             kind="primary", icon="start", width=166, height=41, size=14)
        self.action.pack(side="right")
        self.stop = Button(row, t, tr("Stopp", "Stop"), s.stop, icon="stop", kind="danger", height=41)
        self.stop.pack(side="right", padx=d(10))
        self.state = t.label(row, tr("Live ist aus", "Live is off"), 15, TEXT, True)
        self.state.pack(side="left")
        self.counters = t.label(card, tr("Erst nach deiner Bestätigung beginnt die lokale Fensteraufnahme.",
                                         "Local window capture starts only after you confirm."), 13, MUTED)
        self.counters.pack(fill="x")
        row = s.row(card, 32)
        self.phone_button = Button(row, t, tr("Telefon…", "Phone…"), self.open_phone,
                                   width=130, kind="link", height=30)
        self.phone_button.pack(side="right")
        self.phone_button.set_enabled(False)
        self.startup = t.check(row, tr("Studio auf der Live-Seite öffnen. Das Mikrofon bleibt aus.",
                                        "Open Studio on the Live page. Microphone stays off."), self.open_live)
        self.startup.command = self.change_startup
        self.startup.pack(side="left")
        self.locked.append(self.startup)

    def close_phone(self):
        self.phone_phase = self.phone_state = None
        if self.phone:
            self.phone.close()
        if hasattr(self, "phone_button") and self.phone_button.winfo_exists():
            self.phone_button.set_enabled(False)

    def open_phone(self):
        if (not self.phone_phase or not self.s.job or self.s.job.stopping or self.s.closing
                or self.s.operation != "live" or self.s.page != "live"):
            return
        if self.phone:
            self.phone.deiconify()
            self.phone.lift()
        else:
            from .studio_phone import PhoneDialog
            PhoneDialog(self)

    def _phone_status(self, status, requests):
        if status in ("stopped", "error") or not self.s.job or self.s.job.stopping:
            self.close_phone()
            return
        state = status, requests if type(requests) is int else None
        if state == self.phone_state:
            return
        self.phone_state = state
        self.phone_phase = ("paused" if status == "paused" else
                            "busy" if self.pending or status in ("activating", "working", "busy") else
                            "review" if status in ("ambiguous", "unverified", "needs_input") else "ready")
        self.phone_button.set_enabled(True)
        if self.phone:
            self.phone.status_changed(self.phone_phase)

    def toggle_bar(self):
        if self.bar:
            self.bar.dismiss()
        elif self.s.job is None:
            self.compact.set(not self.compact.get())
            if self.compact.get() and not self.activate.get():
                self.s.note(tr("Für Folgeaufträge bei Fokusverlust braucht Live „Fenster aktivieren“.",
                               "Live needs Bring to front to handle follow-ups after focus moves."))
        else:
            self.open_bar()

    def open_bar(self):
        if (self.bar or not self.s.job or self.s.job.stopping or self.s.operation != "live"
                or self.s.closing or self.s.page != "live"):
            return
        if self.phone:
            self.phone.close()  # Never hide a phone listener behind the compact view.
        from .studio_live_bar import LiveBar
        self.compact.set(True)
        try:
            LiveBar(self)
        except tk.TclError:
            self.compact.set(False)
            self.s.note(tr("Die schwebende Leiste ist nicht verfügbar. Live läuft im Studio weiter.",
                           "The floating bar is unavailable. Live continues in Studio."), WARN)

    def change_startup(self):
        from .companion_preferences import set_live_page
        enabled = not self.open_live.get()
        if set_live_page(enabled):
            self.open_live.set(enabled)
        else:
            self.s.note(tr("Startseite konnte nicht gespeichert werden.", "Could not save the startup page."), WARN)

    def choose(self):
        s = self.s

        def show(data):
            if not data.get("windows"):
                s.note(tr("Keine sichtbaren Fenster gefunden.", "No visible windows found."), WARN)
                return
            Picker(s.root, s.t, data["windows"], self.window.get("window"), self.region, self.bind)

        s.run(["windows"], tr("Fenster ermitteln", "Finding windows"), show)

    def assessment(self):
        if self.s.job or self.s.local_planner:
            return
        result = simpledialog.askstring(
            tr("Lokale Bildanalyse", "Local image analysis"),
            tr("Welchen nächsten Schritt soll der lokale SkyUse-Dienst beurteilen?\n"
               "Während Live erhält er Bilder aus dem Ausschnitt. Er benötigt Bildunterstützung.\n"
               "Lass die Zeile leer, um die Analyse auszuschalten.",
               "What next step should the local SkyUse service assess?\n"
               "It receives images from the region during Live and must support vision.\n"
               "Leave the field blank to turn off analysis."),
            initialvalue=self.watch, parent=self.s.root)
        if result is not None:
            self.watch = result.strip()
            self.s.render()

    def bind(self, window, size, region):
        if self.window:
            self.reset()
        self.window, self.size, self.region = window, size, region
        self.s.render()

    def example(self):
        if self.text.get().strip() and not self.s.ask(
                tr("Auftrag ersetzen", "Replace request"),
                tr("Deinen Text durch das Beispiel ersetzen?", "Replace your text with the example?")):
            return
        self.text.set(tr("Zeige „Speichern“", 'Show "Save"'))
        self.entry.focus_set()

    def busy(self, busy):
        if not spec.supports_pilot(self.s.platform):
            return
        for button in self.locked:
            button.set_enabled(not busy)
        self.stop.set_enabled(busy)
        active = busy and self.s.operation == "live"
        if not active:
            self.close_phone()
        self.bar_toggle.set_enabled(not busy or active)
        if self.bar and not active:
            self.bar.dismiss()
        self.action.text = tr("Senden", "Send") if active else tr("Live starten", "Start Live")
        self.action.set_enabled(not busy or (active and self.ready and not self.pending))
        if active and not self.ready:
            self.state.configure(text=tr("Live startet …", "Starting Live…"), fg=PINK)

    def submit(self, *_):
        s = self.s
        if not spec.supports_pilot(s.platform):
            return "break"
        try:
            if s.job:
                if s.operation != "live" or s.job.stopping or not self.ready or self.pending:
                    return "break"
                text = request_text(self.text.get())
                if not text:
                    raise ValueError(tr("Gib einen Folgeauftrag ein.", "Enter a follow-up request."))
                s.job.followup(text)
                self.pending = True
                self._phone_status("working", None)
                self.sent_text = text
                self.action.set_enabled(False)
                self.text.set("")
                s.note(tr("Auftrag übermittelt.", "Request sent."))
                return "break"
            target = s.local_planner
            plan = live_plan(platform=s.platform, companion=s.companion, window=self.window,
                             size=self.size, region=self.region, text=self.text.get(),
                             activate=self.activate.get(), apply=self.apply.get(), mic=self.mic.get(),
                             stt=s.stt.get().strip(), provider=target.provider if target else s.provider.get(),
                             decider="local" if target else s.decider.get(), watch="" if target else self.watch)
            if target:
                from .studio_bound_planner import with_target
                plan = with_target(plan, target)
        except (ValueError, OSError) as exc:
            s.note(str(exc), WARN)
            if self.bar:
                self.bar.status.configure(text=tr("Auftrag prüfen", "Check the request"), fg=WARN)
            return "break"
        if s.ask(tr("Live starten?", "Start Live?"), plan.disclosure):
            s.run(plan.args, tr("Live-Begleitung", "Live guidance"), self.finished)
            if s.job:
                self.text.set("")
                if self.compact.get():
                    self.open_bar()
            else:
                self.reset()
                self.s.render()
        return "break"

    def receive(self, chunk):
        lines = (self.tail + chunk).split("\n")
        self.tail = lines.pop()[-8192:]
        for line in lines:
            try:
                payload = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(payload, dict) or payload.get("event") != "live":
                continue
            status = payload.get("status")
            label = status_text(status) if isinstance(status, str) else None
            if not label:
                continue
            if status == "activating" and (not self.activate.get() or self.s.platform != "win32"
                                           or not self.s.job.grant_focus(payload.get("owner"))):
                self.s.stop()
                return
            self.paused = status == "paused"
            self.listening = (payload.get("mic") is True
                              and status not in ("stopped", "error", "working", "paused"))
            self.ready = (status not in ("stopped", "error", "activating", "working", "busy")
                          and (not self.paused or self.activate.get()))
            if payload.get("origin") == "stdio" or status in ("idle", "needs_input", "busy"):
                # The worker may decline a request while the user moves from the
                # target to the bar. Keep an unsent draft, never replay it.
                if (self.pending and status in ("paused", "busy")
                        and not self.text.get() and self.sent_text):
                    self.text.set(self.sent_text)
                self.sent_text = ""
                self.pending = False
            self._phone_status(status,payload.get("requests"))
            self.action.set_enabled(self.ready and not self.pending and not self.s.job.stopping)
            color = WARN if status in ("error", "ambiguous", "unverified", "needs_input", "paused") else GREEN
            self.state.configure(text=label, fg=color)
            def count(key):
                value = payload.get(key)
                return str(value) if type(value) is int and 0 <= value < 10**8 else "–"
            mode = tr("Steuerung", "Control") if payload.get("mode") == "drive" else tr("Hinweise", "Guidance")
            parts = [mode, tr("Bilder ", "Frames ") + count("frames"),
                     tr("Aufträge ", "Requests ") + count("requests"), tr("Eingaben ", "Inputs ") + count("applied")]
            if payload.get("mic") is True:
                parts.append(tr("Mikrofon an", "Mic on"))
            if self.watch:
                advice = {"WAIT": tr("Warten", "Wait"), "REPLAN": tr("Neu planen", "Replan"),
                          "ACT": tr("Handeln", "Act"), "SAFETY_BLOCK": tr("Stopp", "Stop"),
                          "DONE": tr("Fertig", "Done")}.get(str(payload.get("advice")))
                if advice:
                    parts.append(tr("Rat ", "Advice ") + advice)
            self.counters.configure(text="    ·    ".join(parts))
            if self.bar:
                self.bar.refresh()

    def ended(self, result):
        self.reset()
        self.s.render()
        self.state.configure(text=tr("Live ist aus", "Live is off"), fg=TEXT)
        message = tr("Alle Live-Freigaben zurückgesetzt.", "All Live permissions reset.")
        stats = [result.get(key) for key in ("frames", "requests", "applied")]
        if all(type(n) is int and 0 <= n < 10**8 for n in stats):
            message += tr("   ·   Bilder {}    Aufträge {}    Eingaben {}",
                          "   ·   Frames {}    Requests {}    Inputs {}").format(*stats)
        self.counters.configure(text=message)

    def finished(self, result):
        if result.get("effect_unknown") or result.get("check_effect_before_retry"):
            self.s.note(tr("Live beendet. Prüfe das Ergebnis, bevor du den Auftrag wiederholst.",
                           "Live ended. Check the result before repeating the request."), WARN)
        elif result.get("reason") == "manual_stop":
            self.s.note(tr("Manuell gestoppt. Überprüfe das Fenster vor dem nächsten Start.",
                           "Stopped manually. Check the window before restarting."), WARN)
        else:
            self.s.note(tr("Live-Sitzung beendet.", "Live session ended."))
