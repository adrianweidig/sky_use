"""A user-started, local-only Live session. No capture or audio in Studio."""
from __future__ import annotations

from dataclasses import replace
import json
import re
import tkinter as tk
from tkinter import simpledialog

from . import studio_commands as spec
from . import studio_choices, studio_heard
from .studio_i18n import language, tr
from .studio_picker import Picker
from .studio_theme import BLUE, CARD, FIELD, GREEN, MUTED, PINK, TEXT, WARN, Button


def request_text(value: str) -> str:
    if len(value) > 1024 or not value.isprintable():
        raise ValueError(tr("Nutze eine Zeile mit höchstens 1024 Zeichen.",
                            "Use a single line of up to 1,024 characters."))
    return value.strip()


def live_request(value: str) -> tuple[bool, str]:
    """Keep the original question intact and never infer control from its prefix."""
    from .live_questions import lookup, visual_question
    from .live_scope import split_grant
    text = request_text(value)
    if visual_question(text) or lookup(text) is not None:
        return False, text
    return split_grant(text)


def offer_app(studio, text, current):
    """Offer one local launch for a typed app request, without a Live grant."""
    if studio.platform != "win32" or studio.job or not spec.application_search(text):
        return False
    from .desktop_commands import parse
    from . import learning
    from portable_input import BLOCKED
    from risk import category
    command = parse(text)
    if not command or command.kind != "open_app":
        return False

    def resolve():
        found = learning.find(command.target)
        if found.get("unique") is not True:
            return None
        row = found["matches"][0]
        if (row.get("score") != 100 or row.get("launchable") is not True
                or category(row["name"]) or row["name"].casefold() in BLOCKED):
            return None
        return row

    try:
        row = resolve()
        if not row:
            return False
        args = spec.open_action(row)
    except (OSError, ValueError):
        return False
    if not studio.ask(tr("App einmal öffnen?", "Open app once?"),
                      tr("„{}“ auf diesem Gerät starten? Das gibt weder den Bildschirm noch die Steuerung frei.",
                         "Open “{}” on this device? This shares no screen and grants no input access.").format(row["name"])):
        return True
    try:
        unchanged = not studio.job and current() == text and resolve() == row
    except (ValueError, OSError):
        unchanged = False
    if not unchanged:
        studio.note(tr("Auswahl geändert. Die App bleibt geschlossen.",
                       "Selection changed. No launch requested."), WARN)
        return True

    def opened(data):
        if data.get("launched") is True and data.get("matched_by") == "local_app_index" and data.get("windows"):
            studio.note(tr("Fenster von „{}“ sichtbar.", "A window for “{}” is visible.").format(row["name"]))
        elif data.get("launched") is True:
            studio.note(tr("Start angefordert. Prüfe das Fenster vor einem weiteren Versuch.",
                           "Launch requested. Check the window before trying again."), WARN)
        else:
            studio.note(tr("Start nicht bestätigt. Prüfe die App.", "Launch unconfirmed. Check the app."), WARN)

    studio.run([*args, "--wait-window-ms", "5000"], tr("Programm starten", "Launching app"), opened)
    return True


def is_screen(window):
    return window.get("kind") in ("monitor", "desktop")


def quick_prompt(voice, stt=None):
    from .wake_audio import hybrid_enabled
    if stt in spec.BUNDLED_STT and hybrid_enabled(voice.word):
        return tr("Sage „{0}“ und warte auf das Signal. SkyUse prüft unklare Wörter zusätzlich lokal. "
                  "Die Aufnahme wird nicht gespeichert.",
                  "Say “{0}” and wait for the cue. SkyUse checks uncertain phrases locally. "
                  "Audio is not saved.").format(voice.word)
    if voice.mode == "off":
        prompt = tr("Sage „{}“ allein. Warte mit dem Auftrag auf das Signal in der Leiste.",
                    "Say “{}” on its own. Wait for the prompt on the bar before speaking your command.").format(voice.word)
    else:
        prompt = tr("Sage „{word}“. Nach „{answer}“ hast du {wait} Sekunden für deinen Auftrag.",
                    "Say “{word}”. After “{answer}” you have {wait} seconds to start your request."
                    ).format(word=voice.word, answer=voice.acknowledgment(language()), wait=voice.wait)
    return prompt + " " + tr("Schnellstart prüft nur das Klangmuster. Sprich den Auftrag getrennt. "
                             "„Stopp“ wirkt erst nach der Aktivierung.",
                             "Quick wake checks only the sound pattern. Speak the command separately. "
                             "Voice stop works only after activation.")


def live_plan(*, platform, companion, window, size, region, text="", activate=False,
              apply=False, mic=False, stt="", provider="", decider="local", watch="",
              voice=None, device=None, device_key="", device_name="", full_access=False, whole_window=False,
              personal=False):
    """Build the exact scope shown in the confirmation. Never import Pilot grants."""
    from . import live_scope
    from .live_voice import Voice
    from .studio_choices import check_name
    if type(personal) is not bool or personal and not mic:
        raise ValueError(tr("Prüfe Mikrofon und Stimme.", "Check microphone and voice."))
    if not spec.supports_pilot(platform):
        raise ValueError(tr("Live benötigt Windows, macOS oder X11.",
                            "Live requires Windows, macOS or X11."))
    token = window.get("window", "")
    screen = is_screen(window)
    if not isinstance(token, str) or not (
            (screen and platform == "win32" and live_scope.SCREEN.fullmatch(token)
             and token.startswith(window["kind"] + "-"))
            or (not screen and re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}", token))):
        raise ValueError(tr("Wähle zuerst ein Fenster oder einen Bildschirm.",
                            "Choose a window or screen first."))
    text = request_text(text)
    from .live_questions import is_question, visual_question
    if is_question(text):
        # A question starts a guidance session even if control was selected
        # earlier. The disclosure below is assembled from the actual grants.
        full_access = activate = apply = False
        provider, decider, watch = provider if visual_question(text) else "", "local", ""
    if full_access and (not (screen or whole_window) or watch):
        raise ValueError(tr("Wähle für Vollzugriff eine ganze Fläche und schalte die Schrittprüfung aus.",
                            "For full access, select a complete view and turn off step checks."))
    if screen and (whole_window or not full_access and (apply or activate)):
        raise ValueError(tr("Zur Steuerung auf dem Bildschirm brauchst du Vollzugriff für diese Sitzung.",
                            "To control apps on a shared screen, enable full access for this session."))
    try:
        x, y, w, h = live_scope.region(region, size, whole=whole_window or screen)
        if (screen or whole_window) and window.get("bounds") and tuple(window["bounds"][2:]) != (w, h):
            raise ValueError("invalid_whole_source")
    except (TypeError, ValueError):
        raise ValueError(tr("Größe geändert. Bitte wähle den Bereich erneut.",
                            "Size changed. Please select the area again.")) from None
    if screen:
        args = ["live", "--screen", token, "--share-screen"]
    else:
        args = ["live", "--window", token, "--share-window"]
        args += ["--whole-window"] if whole_window else ["--region", *map(str, region)]
    args += ["--stdio", "--lang", language(), "--seconds", "600", "--fps", "8"]
    if text:
        args += ["--text", spec.clean(text, tr("Auftrag", "Task"))]
    provider, decider = provider.strip(), decider.strip()
    if decider not in ("local", "skyuse"):
        raise ValueError(tr("Wähle unter „Verbindung“ die integrierten Regeln oder ein lokales Modell.",
                            "Choose built-in rules or a local model in Connection."))
    args += ["--decider", decider]
    if provider:
        vendor, _, name = spec.model(provider, tr("Planer", "Planner")).partition(":")
        if (vendor not in ("ollama", "vllm", "lmstudio", "omlx", "openai-compatible")
                or not name or name.startswith(":")):
            raise ValueError(tr("Live nutzt nur lokale Modelle. Wähle eine lokale Verbindung oder Direktbefehle.",
                                "Live uses local models only. Choose a local connection or direct commands."))
        if not companion.get("enabled"):
            raise ValueError(tr("Richte zuerst Freefall unter „Verbindung“ ein.",
                                "Set up Freefall in Connection first."))
        args += ["--provider", provider]
    name = " ".join(str(window.get("app") or "App").split())[:80]
    if screen:
        capture = tr("SkyUse sieht 10 Minuten lang alles auf „{name}“ ({w} × {h}), auch andere Fenster "
                     "und Benachrichtigungen. Schließe vertrauliche Inhalte vor dem Start.",
                     "For up to 10 minutes SkyUse sees everything on “{name}” ({w} × {h}), including other "
                     "windows and notifications. Close private content before starting.").format(name=name, w=w, h=h)
    elif whole_window:
        capture = tr("SkyUse erfasst das ganze Fenster „{name}“ ({w} × {h}) lokal für bis zu 10 Minuten.",
                     "SkyUse captures the entire “{name}” window ({w} × {h}) locally for up to 10 minutes."
                     ).format(name=name, w=w, h=h)
    else:
        capture = tr("SkyUse erfasst das Fenster „{name}“ lokal für bis zu 10 Minuten. "
                     "Nur der Ausschnitt {w} × {h} ab ({x}, {y}) wird ausgewertet.",
                     "SkyUse captures the “{name}” window locally for up to 10 minutes. "
                     "Only the {w} × {h} region at ({x}, {y}) is analyzed."
                     ).format(name=name, w=w, h=h, x=x, y=y)
    notes = [capture, (provider or tr("Direktbefehle", "Direct commands")) + "    " + check_name(decider)]
    if provider and platform == "win32":
        notes.append(tr("Bei einer Bildfrage beschreibt der geprüfte lokale Planer nur die freigegebene Ansicht. "
                        "Mit Zuhören und gesprochener Antwort ist die Beschreibung hörbar.",
                        "For image questions the checked local planner describes only the shared view. "
                        "Listening with spoken replies reads the description aloud."))
    if full_access:
        activate = apply = True
        if decider == "skyuse":
            notes.append(decision_notice())
        args.append("--full-access")
        notes.append(tr("Vollzugriff bis zum Stopp. SkyUse darf auf deine Aufträge hin Anwendungen starten, "
                        "Fenster wechseln, lokale Ordner und Unterordner öffnen, die neuen Fenster sehen und "
                        "darin Maus und Tastatur bedienen. Es gelten die Rechte deines Benutzerkontos. "
                        "Outlook-Entwürfe können im Postfach gespeichert werden. Es wird keine E-Mail versendet.",
                        "Full access until you stop. On your requests SkyUse may open apps, switch windows, open "
                        "local folders and subfolders, see the new windows and control them with the mouse and keyboard. "
                        "Your account permissions apply. Outlook drafts may be saved to the mailbox. No email will be sent."))
    if apply:
        args.append("--apply")
        if not full_access:
            notes.append(tr("Maus und Tastatur sind für diesen und weitere Aufträge der Sitzung freigegeben. "
                            "Die Bildsuche nutzt nur den gewählten Bereich. Tasten gehen an das fokussierte Feld im gewählten Fenster.",
                            "Mouse and keyboard input is enabled for this task and all follow-ups in this session. "
                            "Image search uses only the chosen area. Keys go to the focused field in the selected window."))
    else:
        notes.append(tr("Nur Hinweise. Du steuerst Maus und Tastatur selbst.",
                        "Guidance only. You control the mouse and keyboard."))
    if activate:
        args.append("--activate")
        if platform == "win32":
            args.append("--report-owner")
        if not full_access:
            notes.append(tr("SkyUse darf das Fenster auch bei Folgeaufträgen in den Vordergrund holen.",
                            "SkyUse may bring this window to the front, including for follow-ups."))
    if mic:
        if not companion.get("enabled") or not companion.get("local_stt") or stt not in spec.BUNDLED_STT:
            raise ValueError(tr("Richte zuerst die lokale Spracherkennung und ein Modell unter „Verbindung“ ein.",
                                "Set up local speech recognition and a model in Connection first."))
        voice = voice or Voice()
        if type(voice) is not Voice or device is not None and (type(device) is not int or not 0 <= device <= 999999):
            raise ValueError(tr("Prüfe Mikrofon und Stimme.", "Check microphone and voice."))
        if personal:
            voice = replace(voice, alternate="")
            args.append("--personal-wake")
        args += ["--mic", "--stt", stt, *voice.args()]
        if device is not None:
            if not isinstance(device_key, str) or not re.fullmatch(r"[a-f0-9]{64}", device_key):
                raise ValueError(tr("Wähle das Mikrofon erneut.", "Select the microphone again."))
            args += ["--mic-device", str(device), "--mic-device-key", device_key]
        elif device_key:
            raise ValueError(tr("Wähle das Mikrofon erneut.", "Select the microphone again."))
        note = tr("Die Spracherkennung läuft lokal. Sage „{word}“ und dann deinen Auftrag. "
                  "Die Aufnahme pausiert bei Antworten und Aktionen. Esc oder „Stopp“ beendet die Sitzung.",
                  "Microphone audio is recognized locally. Say “{word}” and give your request. "
                  "Recording pauses during replies and actions. Press Esc or say “Stop” to end the session."
                  ).format(word=voice.word)
        if voice.mode != "off":
            note += " " + tr("Du hörst „{answer}“.", "You will hear “{answer}”.").format(answer=voice.acknowledgment(language()))
        if voice.alternate:
            note += " " + tr("Auch „{}“ allein aktiviert SkyUse.", "“{}” alone also wakes SkyUse.").format(voice.alternate)
        if personal:
            note = quick_prompt(voice, stt)
        selected = (" ".join(str(device_name).split())[:110] if device is not None else
                    tr("Standardmikrofon", "Default microphone"))
        notes.append(note + " " + studio_heard.disclosure(screen=screen) + "\n" +
                     tr("Mikrofon", "Microphone") + "    " + selected)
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
        "paused": tr("Pausiert wegen Fokusverlust", "Paused after focus loss"),
        "activating": tr("Fenster aktivieren …", "Bringing window to front…"),
        "stopped": tr("Sitzung beendet", "Session ended"),
        "error": tr("Live unterbrochen", "Live interrupted"),
    }.get(status)


def wake_wait(payload):
    """Keep the wait stable across recognition and reopening between attempts."""
    stage = payload.get("mic_stage")
    return (payload.get("awaiting_command") is not True
            and (stage in ("listening", "quiet", "speech", "transcribing")
                 or stage in (None, "", "opening") and bool(payload.get("voice_notice"))))


def voice_prompt(payload):
    """Short indicator and local explanation. No transcript or custom wake phrase."""
    notice = payload.get("voice_notice")
    if (not notice or payload.get("outcome")
            or payload.get("status") in ("error", "stopped", "paused", "working", "verified")):
        return None
    if notice == "output_fallback":
        # A cue alone does not mean the microphone has reopened yet.
        if (payload.get("awaiting_command") is True and payload.get("mic") is True
                and payload.get("mic_stage") in ("quiet", "listening")):
            return (tr("Jetzt sprechen", "Speak now"),
                    tr("Ein Ton ersetzt die Antwort. Sag jetzt deinen Auftrag.",
                       "A tone replaced the reply. Say your request now."))
    elif wake_wait(payload):
        if notice == "speech_unavailable":
            return (tr("Kein Ton. Wort wiederholen", "No reply. Repeat the wake phrase"),
                    tr("Kein Antwortton. Kein Folgeauftrag aufgenommen. Wiederhole das Aktivierungswort.",
                       "Reply failed. No follow-up was recorded. Say the wake phrase again."))
        if notice == "wake_missed":
            return (tr("Aktivierungswort nicht erkannt", "Wake phrase not recognized"),
                    tr("Sprache gehört. Sag das Aktivierungswort erneut.",
                       "Speech detected. Say the wake phrase again."))
    return None


def speech_status(payload, word):
    stage = payload.get("mic_stage")
    prompt = voice_prompt(payload)
    if prompt:
        return prompt[0]
    if wake_wait(payload):
        return tr("Warte auf das Aktivierungswort", "Waiting for wake phrase")
    if stage == "speech":
        return tr("Ich höre dich", "Hearing you")
    if stage == "speaking":
        return tr("SkyUse spricht", "SkyUse is speaking")
    if stage in ("warming", "transcribing"):
        return (tr("Sprachmodell lädt", "Loading speech model") if stage == "warming"
                else tr("Verarbeite Sprache", "Transcribing speech"))
    if payload.get("awaiting_command") is True:
        if payload.get("mic") is not True:
            return tr("Starte Mikrofon", "Starting microphone")
        return tr("Jetzt den Auftrag sagen", "Speak your command now")
    if stage == "opening":
        return tr("Starte Mikrofon", "Starting microphone")
    return None


def decision_notice():
    return tr("Bei App-Befehlen prüft das lokale Entscheidungsmodell nur die Formulierung ohne den App-Namen.",
              "For app commands, the local decision model checks only the wording with the app name removed.")


def feedback(payload):
    prompt = voice_prompt(payload)
    if prompt:
        return prompt[1]
    from .live_feedback import messages
    reasons = messages(tr)
    notice = payload.get("voice_notice")
    if notice != "speech_unavailable" and not payload.get("outcome"):
        message = reasons.get(str(notice))
        if message:
            return message
    return reasons.get(str(payload.get("reason")))


def show_feedback(view, payload, color, message):
    """Expire a voice hint on the next turn without erasing a newer user-facing note."""
    if message:
        if message != view.last_feedback:
            notice = payload.get("voice_notice")
            warning = color == WARN or notice and notice not in ("output_fallback", "wake_missed")
            view.s.note(message, WARN if warning else BLUE)
        view.last_feedback = message
        view.voice_feedback = bool(payload.get("voice_notice"))
    elif view.voice_feedback:
        status = getattr(view.s, "status", None)
        if status is not None and status["text"] == view.last_feedback:
            view.s.note("")
        view.last_feedback, view.voice_feedback = "", False


class Live:
    def __init__(self, studio):
        from .live_voice import load
        from .studio_composer import Composer
        self.s = studio
        self.voice, self.device, self.voice_dialog = load(), None, None
        self.full = tk.BooleanVar(studio.root)
        self.window, self.size, self.region = {}, (), ()
        self.activate, self.apply, self.mic = (tk.BooleanVar(studio.root) for _ in range(3))
        self.open_live = tk.BooleanVar(studio.root, value=studio.page == "live")
        self.compact, self.bar = tk.BooleanVar(studio.root), None
        self.phone = None
        self.answer = tk.StringVar(studio.root)
        self.text = tk.StringVar(studio.root)
        self.composer = Composer(self.text)
        self.reset()
        self.text.trace_add("write", self._update_paused)

    def _can_ask(self):
        from .live_questions import visual_question
        return self.ready or (self.paused and not self.awaiting_view and visual_question(self.text.get()))

    def _update_paused(self, *_):
        if self.paused and self.s.job and self.s.operation == "live" and not self.s.job.stopping:
            self.action.set_enabled(self._can_ask() and not self.pending)
            if self.bar:
                self.bar.refresh()

    def reset(self):
        self.composer.clear()
        self.close_phone()
        if self.bar:
            self.bar.dismiss()
        for flag in (self.activate, self.apply, self.mic, self.compact, self.full):
            flag.set(False)
        self.device = None
        self.device_key = self.device_name = ""
        self.last_feedback = ""
        self.voice_feedback = False
        self.answer.set("")
        self.ready = self.pending = self.paused = self.listening = self.awaiting_view = False
        self.sent_text = ""
        self.tail = ""
        self.result = {}
        self.shared_provider = ""
        self.waiting = False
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
        card = s.card(190, pad=15)
        row = s.row(card, 38, 4)
        t.label(row, tr("Bild und Steuerung", "View and control"), 17, bold=True).pack(side="left")
        self.choose_button = Button(row, t, tr("Ansicht wählen", "Choose view"), self.choose, icon="window")
        self.choose_button.pack(side="right")
        self.locked.append(self.choose_button)
        watch = Button(row, t, tr("Prüfung an", "Check on") if self.watch else
                       tr("Schritt prüfen", "Check step"), self.assessment, kind="link", height=34)
        watch.pack(side="right", padx=d(8))
        self.locked.append(watch)
        label = (tr("Wähle einen Ausschnitt, ein Fenster oder einen Bildschirm.",
                    "Choose a region, window or display.") if s.platform == "win32" else
                 tr("Wähle einen Ausschnitt oder ein ganzes Fenster.", "Choose a region or an entire window."))
        if self.window:
            x, y, w, h = self.region
            area = "" if is_screen(self.window) else tr("Ganzes Fenster", "Entire window") if self.whole else tr("Ausschnitt", "Region")
            label = "    ".join(filter(None, ((self.window.get("app") or "App")[:32], area, f"{w} × {h}")))
        t.label(card, label, 13, BLUE if self.window else MUTED).pack(fill="x")
        row = s.row(card, 35)
        self.permissions = []
        for flag, title in ((self.activate, tr("Fenster aktivieren", "Bring to front")),
                            (self.apply, tr("Maus und Tastatur", "Mouse and keyboard")),
                            (self.full, tr("Vollzugriff für diese Sitzung", "Full access this session"))):
            option = t.check(row, title, flag)
            option.command = lambda current=flag: self.permission(current)
            option.pack(side="left", padx=(0,d(16)))
            self.locked.append(option)
            self.permissions.append(option)
        row = s.row(card, 36, 3)
        self.voice_button = Button(row, t, tr("Stimme und Sprache", "Voice and language"),
                                   self.voice_settings, icon="settings", height=32)
        self.voice_button.pack(side="right")
        self.mic_button = t.check(row, tr("Zuhören", "Listen"), self.mic)
        self.mic_button.command = self.toggle_mic
        self.mic_button.pack(side="left", padx=(0,d(12)))
        self.locked.extend([self.voice_button,self.mic_button])
        self.scope_note = t.label(card,"",12,MUTED)
        self.scope_note.pack(fill="x")
        self.voice_changed()
        self.scope_hint()
        card = s.card(176,pad=15)
        row = s.row(card, 31, 7)
        t.label(row, tr("Auftrag und Folgefragen", "Requests and follow-ups"), 16, bold=True).pack(side="left")
        self.examples = Button(row, t, tr("Beispiel", "Example"), self.example, kind="link", height=30)
        self.examples.pack(side="right")
        if s.platform == "win32" and s.companion.get("enabled"):
            from . import studio_providers
            self.providers_button = Button(row,t,tr("KI-Anbieter", "AI providers"),
                                           lambda:studio_providers.open_dialog(s), kind="link", height=30)
            self.providers_button.pack(side="right")
            self.locked.append(self.providers_button)
        self.bar_toggle = t.check(row, tr("Schwebende Leiste", "Floating bar"), self.compact)
        self.bar_toggle.command = self.toggle_bar
        self.bar_toggle.pack(side="right", padx=d(10))
        self.entry = t.entry(card, self.text)
        self.composer.attach(self.entry)
        self.entry.pack(fill="x", ipady=d(7))
        self.entry.bind("<Return>", self.submit)
        self.heard_row = studio_heard.HeardRow(card, s, lambda: None)
        self.helper = t.label(card, tr("Tippen oder sprechen. Mit Bildmodell auch „Was siehst du?“ fragen. Esc stoppt.",
                                      "Type or speak. With vision, ask “What do you see?” Esc stops Live."), 13, MUTED)
        self.helper.pack(fill="x", pady=(d(7), d(3)))
        self.connection_controls = row = s.row(card, 33)
        if s.local_planner:
            settings = s.planner_row(row)
        else:
            settings, scan = studio_choices.connection_row(s, row)
            self.locked.append(scan)
        self.locked.append(settings)
        card = s.card(133, bottom=0, pad=15)
        row = s.row(card, 42, 6)
        self.action = Button(row, t, tr("Live starten", "Start Live"), self.submit,
                             kind="primary", icon="start", width=166, height=41, size=14)
        self.action.pack(side="right")
        self.stop = Button(row, t, tr("Stopp", "Stop"), s.stop, icon="stop", kind="danger", height=41)
        self.stop.pack(side="right", padx=d(10))
        self.state = t.label(row, tr("Live ist aus", "Live is off"), 15, TEXT, True)
        self.state.pack(side="left")
        self.counters = t.label(card, tr("SkyUse erfasst die gewählte Ansicht erst nach deiner Bestätigung.",
                                         "SkyUse captures the selected view only after you confirm."), 13, MUTED)
        self.counters.pack(fill="x")
        row = s.row(card, 32)
        self.phone_row = row
        self.answer_box = tk.Text(row, height=2, width=1, relief="flat", wrap="word", borderwidth=0,
                                  bg=CARD, fg=TEXT, font=t.f(13), state="disabled", exportselection=False)
        self.answer_scroll = tk.Scrollbar(row, command=self.answer_box.yview)
        self.answer_box.configure(yscrollcommand=self.answer_scroll.set)
        self.phone_button = Button(row, t, tr("Telefon…", "Phone…"), self.open_phone,
                                   width=130, kind="link", height=30)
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
            self.phone_button.pack_forget()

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
        if not self.phone_button.winfo_manager():
            self.phone_button.pack(side="right")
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

    @property
    def whole(self):
        return bool(self.size and not is_screen(self.window) and tuple(self.region) == (0,0,*self.size))

    def voice_settings(self):
        if not self.s.job:
            from .studio_voice import open_dialog
            open_dialog(self)

    def toggle_mic(self):
        self.mic.set(not self.mic.get())
        self.voice_changed()
        if self.mic.get() and getattr(self.s, "auto_status", False) and self.s.companion.get("local_stt"):
            from .studio_discovery import start_scan
            start_scan(self.s)
        if self.mic.get() and not self.s.companion.get("local_stt"):
            self.s.note(tr("Unter „Verbindung“ kannst du die lokale Sprache einrichten.",
                           "Set up local speech in Connection."), WARN)

    def voice_changed(self):
        if self.s.page == "listen" and hasattr(self.s,"listener"):
            self.s.listener.voice_changed()

    def scope_hint(self):
        if self.full.get():
            note = tr("SkyUse darf Apps wechseln und lokale Ordner öffnen. Die Freigabe endet mit Live.",
                      "SkyUse can switch apps and open local folders. Access ends with Live.")
        elif is_screen(self.window):
            note = tr("Nur Ansicht. Für Eingaben in Apps wähle Vollzugriff.",
                      "View only. Enable full access to control apps.")
        elif self.apply.get():
            note = tr("Eingaben nur im gewählten Fenster. Esc beendet die Sitzung.",
                      "Input stays in the selected window. Press Esc to stop.")
        else:
            note = tr("SkyUse zeigt Hinweise. Du steuerst Maus und Tastatur.",
                      "SkyUse shows hints. You control the mouse and keyboard.")
        self.scope_note.configure(text=note,fg=PINK if self.full.get() else MUTED)

    def permission(self, flag):
        if self.s.job:
            return
        on = not flag.get()
        if flag is self.full:
            if on and self.watch:
                self.s.note(tr("Beende zuerst die Schrittprüfung.", "Turn off the step check first."),WARN)
                return
            if on and self.window and not (self.whole or is_screen(self.window)):
                if not self.s.ask(tr("Auf das ganze Fenster erweitern?", "Expand to the entire window?"),
                                  tr("Vollzugriff nutzt das ganze gewählte Fenster und erlaubt App-Wechsel.",
                                     "Full access uses the entire selected window and allows switching apps.")):
                    return
                self.region = (0,0,*self.size)
            self.activate.set(on)
            self.apply.set(on)
        elif is_screen(self.window):
            if not self.full.get():
                self.s.note(tr("Klicke für die Bildschirmsteuerung auf „Vollzugriff für diese Sitzung“.",
                               "Choose Full access this session to control apps on a display."),WARN)
                return
            self.full.set(False)
            self.apply.set(False)
            self.activate.set(False)
        elif not on:
            self.full.set(False)
        flag.set(on)
        if flag is self.full:
            self.s.render()
        else:
            self.scope_hint()

    def choose(self):
        from .desktop_source import list_sources
        s = self.s

        def show(data):
            screens = list_sources() if s.platform == "win32" else []
            choices = [*screens, *data.get("windows", ())]
            if not choices:
                s.note(tr("Keine sichtbaren Fenster gefunden.", "No visible windows found."), WARN)
                return
            Picker(s.root, s.t, choices, self.window.get("window"), self.region, self.bind, allow_whole=True)

        s.run(["windows"], tr("Fenster ermitteln", "Finding windows"), show)

    def assessment(self):
        if self.s.local_planner or self.full.get():
            self.s.note(tr("Die Schrittprüfung braucht eine feste Ansicht ohne Vollzugriff und ohne gebundenen Planer.",
                           "Step checks require a fixed view without full access or a bound planner."),WARN)
            return
        if self.s.job:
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
            self.apply.set(False)
            self.activate.set(False)
            self.full.set(False)
            self.watch = ""
        self.window, self.size, self.region = window, size, region
        if is_screen(window) and not self.full.get():
            self.apply.set(False)
            self.activate.set(False)
        elif not (self.whole or is_screen(window)):
            self.full.set(False)
        self.s.render()

    def example(self):
        show = tr("Zeige „Speichern“", 'Show "Save"')
        if not self.apply.get():
            self.insert_example(show)
            return
        anchor = self.examples
        previous = getattr(self, "_examples", None)
        if previous is not None and previous.winfo_exists():
            previous.destroy()
        menu = self._examples = tk.Menu(anchor, tearoff=False, relief="flat", borderwidth=0,
                                         bg=CARD, fg=TEXT, activebackground=FIELD,
                                         activeforeground=PINK, font=self.s.t.f(13))
        for value in (show, tr("Scroll nach unten", "Scroll down"),
                      tr("Nächster Tab", "Next tab"), tr("Vorheriger Tab", "Previous tab")):
            menu.add_command(label=value, command=lambda text=value: self.insert_example(text))
        menu.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height())

    def insert_example(self, value):
        if self.text.get().strip() and not self.s.ask(
                tr("Auftrag ersetzen", "Replace request"),
                tr("Deinen Text durch das Beispiel ersetzen?", "Replace your text with the example?")):
            return
        self.text.set(value)
        self.entry.focus_set()

    def busy(self, busy):
        if not spec.supports_pilot(self.s.platform):
            return
        for button in self.locked:
            button.set_enabled(not busy)
        self.stop.set_enabled(busy)
        active = busy and self.s.operation == "live"
        if active:
            self.startup.pack_forget()
        elif not self.startup.winfo_manager():
            self.startup.pack(side="left")
        if active and self.mic.get():
            self.helper.pack_forget()
            self.connection_controls.pack_forget()
            if not self.heard_row.winfo_manager():
                self.heard_row.begin(screen=is_screen(self.window))
            self.heard_row.pack(fill="x", pady=(self.s.d(11), 0))
        elif self.heard_row.winfo_manager():
            self.heard_row.update_text("")
            self.heard_row.pack_forget()
            self.helper.pack(fill="x", pady=(self.s.d(7), self.s.d(3)))
            self.connection_controls.pack(fill="x")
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
                if s.operation != "live" or s.job.stopping or not self._can_ask() or self.pending:
                    return "break"
                text = request_text(self.text.get())
                if not text:
                    raise ValueError(tr("Gib einen Folgeauftrag ein.", "Enter a follow-up request."))
                s.job.followup(text)
                self.pending = True
                self._phone_status("working", None)
                self.sent_text = text
                self.action.set_enabled(False)
                self.composer.clear()
                self.text.set("")
                s.note(tr("Auftrag übermittelt.", "Request sent."))
                return "break"
            from .live_questions import is_question, visual_question
            grant, text = live_request(self.text.get())
            if (not grant and not self.full.get() and not self.mic.get() and not self.watch
                    and offer_app(s, text, lambda: self.text.get().strip())):
                return "break"
            if grant and not self.full.get():
                self.permission(self.full)
                if not self.full.get():
                    return "break"
            if not self.window:
                self.choose()
                return "break"
            if self.mic.get():
                from .studio_choices import setup_speech, speech_step
                if speech_step(s) != "ready":
                    setup_speech(s)
                    return "break"
            from . import wake_store, wake_audio
            profile = getattr(getattr(s, "listener", None), "profile", None)
            personal = (self.mic.get() and not (profile and profile.skip_pattern)
                        and (wake_store.has(self.voice.word) or
                             (s.stt.get().strip() in spec.BUNDLED_STT and wake_audio.hybrid_enabled(self.voice.word))))
            question = is_question(text)
            visual = visual_question(text)
            from .provider_routes import selected, disclosure
            image_only = visual or (not text and self.mic.get() and not self.apply.get()
                                    and not self.activate.get() and not self.full.get() and not self.watch)
            external = selected("image") if image_only and not s.preview_planner else ""
            if external:
                if not s.companion.get("enabled"):
                    raise ValueError(tr("Zuerst Freefall einrichten.", "Set up Freefall first."))
                question = True
            direct = not external and studio_choices.direct_live(s, text, self.mic.get())
            if not external and (not question or visual) and not direct and studio_choices.planner_problem(s):
                raise ValueError(studio_choices.planner_error())
            target = None if external or direct or (question and not visual) else s.local_planner
            if visual and not external:
                from .protected_planner import Checked
                if not isinstance(target, Checked):
                    raise ValueError(tr("Für Bildfragen den geschützten Planer unter Verbindung prüfen.",
                                        "Check the protected planner in Connection for visual questions."))
            plan = live_plan(platform=s.platform, companion=s.companion, window=self.window,
                             size=self.size, region=self.region, text=text,
                             whole_window=self.whole, full_access=self.full.get(), voice=self.voice, device=self.device,
                             device_key=self.device_key, device_name=self.device_name, personal=personal,
                             activate=self.activate.get(), apply=self.apply.get(), mic=self.mic.get(),
                             stt=s.stt.get().strip(), provider=target.provider if target else "" if direct or external else s.provider.get(),
                             decider="local" if target or direct or external else s.decider.get(),
                             watch="" if target or direct or external else self.watch)
            if external:
                plan = replace(plan, args=(*plan.args, "--image-provider", external, "--share-image-questions"),
                               disclosure=disclosure("image", external) + "\n\n" + plan.disclosure)
            if direct:
                plan = replace(plan, disclosure=tr(
                    "Planer nicht erreichbar. Diese Sitzung verwendet nur Direktbefehle. Die gespeicherte Wahl bleibt erhalten.",
                    "Planner unavailable. This session uses direct commands only. Your saved choice is preserved.")
                    + "\n\n" + plan.disclosure)
            if target:
                from .studio_bound_planner import with_target
                plan = with_target(plan, target)
        except (ValueError, OSError) as exc:
            s.note(str(exc), WARN)
            if self.bar:
                self.bar.status.configure(text=tr("Auftrag prüfen", "Check the request"), fg=WARN)
            return "break"
        if s.ask(tr("Live starten?", "Start Live?"), plan.disclosure):
            if question:
                # The confirmed question plan explicitly drops all input grants.
                for flag in (self.activate, self.apply, self.full):
                    flag.set(False)
                self.scope_hint()
            if external:
                from .provider_routes import NAMES, parse
                self.shared_provider = NAMES[parse(external)[0]]
            s.run(plan.args, tr("Live-Begleitung", "Live guidance"), self.finished)
            if s.job:
                self.composer.clear()
                self.text.set("")
                if self.compact.get():
                    self.open_bar()
            else:
                self.reset()
                self.s.render()
        return "break"

    def show_answer(self, text):
        self.answer.set(text)
        if text:
            self.counters.pack_forget()
            self.answer_box.configure(state="normal")
            self.answer_box.delete("1.0", "end")
            self.answer_box.insert("1.0", text)
            self.answer_box.configure(state="disabled")
            self.answer_box.yview_moveto(0)
            self.phone_row.configure(height=self.s.d(53))
            self.answer_scroll.pack(side="right", fill="y")
            self.answer_box.pack(side="left", fill="both", expand=True)
        else:
            self.answer_box.pack_forget()
            self.answer_scroll.pack_forget()
            self.phone_row.configure(height=self.s.d(32))
            self.counters.pack(fill="x", before=self.phone_row)
        if self.bar:
            self.bar.show_answer()

    def receive(self, chunk):
        if self.result:
            return
        lines = (self.tail + chunk).split("\n")
        self.tail = lines.pop()
        if len(self.tail) > 16384 or any(len(line) > 16384 for line in lines):
            self.tail = ""
            self.s.stop()
            return
        for line in lines:
            try:
                payload = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(payload, dict):
                continue
            if payload.get("event") in ("heard", "wake_match"):
                if self.mic.get() and self.s.job and not self.s.job.stopping:
                    (self.bar or self).heard_row.receive(payload)
                continue
            if (payload.get("event") in (None, "live") and
                    (payload.get("outcome") in ("completed", "stopped", "error")
                     or payload.get("status") in ("error", "stopped", "verified")
                     or ("event" not in payload and payload.get("reason")))):
                self.result = studio_heard.summary(payload)
                self.tail = ""
                return
            if payload.get("event") != "live" or not self.s.job or self.s.job.stopping:
                continue
            status = payload.get("status")
            label = status_text(status) if isinstance(status, str) else None
            if not label:
                continue
            if status == "activating" and (not self.activate.get() or self.s.platform != "win32"
                                           or not self.s.job.grant_focus(payload.get("owner"))):
                self.s.stop()
                return
            mic = self.mic.get()
            if not mic:
                # The event stream may report progress, never grant microphone access.
                payload.pop("voice_notice", None)
                if status == "listening":
                    label = status_text("ready")
            self.paused = status == "paused"
            self.awaiting_view = self.paused and (payload.get("reason") == "vision_waiting_view"
                                                 or self.awaiting_view)
            if self.awaiting_view:
                label = tr("Zur Bildfrage ins Fenster wechseln", "Switch windows for the image question")
            self.waiting = mic and status not in ("paused", "working", "busy", "activating") and wake_wait(payload)
            self.listening = (mic and payload.get("mic") is True
                              and status not in ("stopped", "error", "working", "paused"))
            self.ready = (status not in ("stopped", "error", "activating", "working", "busy")
                          and not self.awaiting_view and (not self.paused or self.activate.get()))
            if payload.get("origin") == "stdio" or status in ("idle", "needs_input", "busy"):
                # The worker may decline a request while the user moves from the
                # target to the bar. Keep an unsent draft, never replay it.
                if (self.pending and not self.awaiting_view and status in ("paused", "busy")
                        and not self.text.get() and self.sent_text):
                    self.text.set(self.sent_text)
                self.sent_text = ""
                self.pending = False
            self._phone_status(status,payload.get("requests"))
            self.action.set_enabled(self._can_ask() and not self.pending and not self.s.job.stopping)
            color = WARN if status in ("error", "ambiguous", "unverified", "needs_input", "paused") else GREEN
            if status in ("listening", "ready", "idle", "tracking", "searching", "found", "applied", "guided",
                          "unverified", "needs_input", "ambiguous") and mic:
                detail = speech_status(payload, self.voice.word)
                # Background recognition must not briefly replace an outstanding
                # result or a request for clarification on every speech sample.
                if detail and (status in ("listening", "ready", "idle") or payload.get("awaiting_command") is True
                               or voice_prompt(payload)
                               or payload.get("mic_stage") in ("speaking", "warming")):
                    label, color = detail, BLUE if self.waiting or not self.listening else GREEN
                    if payload.get("voice_notice") == "speech_unavailable":
                        color = WARN
            if status == "needs_input":
                label = {
                    "full_access_required": tr("App-Wechsel braucht Vollzugriff", "Switching apps requires full access"),
                    "question_only": tr("Live für Fragen neu starten", "Restart Live for questions only"),
                    "vision_unavailable": tr("Bilddienst prüfen", "Check vision service"),
                    "provider_unavailable": tr("Anbieter prüfen", "Check provider"),
                    "vision_wait_expired": tr("Bildfrage verworfen", "Image question expired"),
                }.get(payload.get("reason") if isinstance(payload.get("reason"), str) else "", label)
            self.state.configure(text=label, fg=color)
            if status == "guided" and payload.get("visual_answer"):
                from .local_vision import clean
                try:
                    self.show_answer(clean(payload["visual_answer"]))
                except ValueError:
                    self.show_answer("")
            elif status in ("working", "needs_input", "paused") and self.answer.get():
                self.show_answer("")
            message = feedback(payload)
            if not message and status == "working":
                message = tr("Auftrag wird geprüft", "Checking the request")
            show_feedback(self, payload, color, message)
            def count(key):
                value = payload.get(key)
                return str(value) if type(value) is int and 0 <= value < 10**8 else "–"
            mode = (tr("Eingaben erlaubt", "Input allowed") if self.apply.get() and payload.get("mode") == "drive"
                    else tr("Nur Hinweise", "Guidance only"))
            if self.shared_provider:
                mode = self.shared_provider + "    " + mode
            parts = [mode, tr("Bilder ", "Frames ") + count("frames"),
                     tr("Aufträge ", "Requests ") + count("requests"), tr("Eingaben ", "Inputs ") + count("applied")]
            if self.listening and not self.waiting:
                parts.append(tr("Mikrofon an", "Mic on"))
            if self.watch:
                advice = {"WAIT": tr("Warten", "Wait"), "REPLAN": tr("Neu planen", "Replan"),
                          "ACT": tr("Handeln", "Act"), "SAFETY_BLOCK": tr("Stopp", "Stop"),
                          "DONE": tr("Fertig", "Done")}.get(str(payload.get("advice")))
                if advice:
                    parts.append(tr("Rat ", "Advice ") + advice)
            self.counters.configure(text="    ".join(parts))
            if self.bar:
                self.bar.refresh()

    def ended(self, result):
        allowed = self.apply.get()
        self.reset()
        self.s.render()
        title = (tr("Live mit Eingaberecht beendet", "Live ended with input enabled") if allowed else
                 tr("Live ohne Eingaberecht beendet", "Live ended without input permission"))
        self.state.configure(text=title, fg=TEXT)
        message = tr("Alle Live-Freigaben zurückgesetzt.", "All Live permissions reset.")
        stats = [result.get(key) for key in ("frames", "requests", "applied")]
        if all(type(n) is int and 0 <= n < 10**8 for n in stats):
            message += tr("\nBilder {}    Aufträge {}    Eingaben {}",
                          "\nFrames {}    Requests {}    Inputs {}").format(*stats)
        self.counters.configure(text=message)

    def finished(self, result):
        if result.get("effect_unknown") or result.get("check_effect_before_retry"):
            self.s.note(tr("Live beendet. Prüfe das Ergebnis, bevor du den Auftrag wiederholst.",
                           "Live ended. Check the result before repeating the request."), WARN)
        elif result.get("reason") in ("speech_unavailable", "wake_profile_unavailable", "provider_unavailable"):
            self.s.note(feedback(result), WARN)
        elif result.get("reason") in ("manual_stop", "user_stop"):
            self.s.note(tr("Manuell gestoppt. Überprüfe das Fenster vor dem nächsten Start.",
                           "Stopped manually. Check the window before restarting."), WARN)
        elif result.get("reason") == "time_limit":
            self.s.note(tr("Die Sitzungszeit ist abgelaufen. Bei Bedarf neu starten.",
                           "The session timed out. Start again if needed."))
        else:
            self.s.note(tr("Live-Sitzung beendet.", "Live session ended."))
