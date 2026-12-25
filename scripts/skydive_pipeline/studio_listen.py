"""Studio controls for one explicitly approved, local listening process."""
from __future__ import annotations

import json
import tkinter as tk
from tkinter import ttk

from . import studio_commands as spec
from .live_voice import Voice
from .microphone import valid_device_key
from .studio_choices import speech_name
from .studio_i18n import language, tr
from .studio_live import feedback, speech_status, status_text
from .studio_theme import BASE, BLUE, FIELD, GREEN, MUTED, PINK, TEXT, WARN, Button


def _durations():
    return {0: tr("Bis zum Stopp", "Until stopped"), 600: tr("10 Minuten", "10 minutes"),
            3600: tr("1 Stunde", "1 hour")}


def _microphone(device, name):
    if device is None:
        return tr("Systemstandard", "System default")
    return " ".join(str(name).split())[:110] or tr("Eingang {}", "Input {}").format(device)


def listen_plan(*, platform, companion, stt, voice, device=None, device_key="", device_name="",
                full_access=False, seconds=0):
    """Keep the disclosure and the command together. Never inherit another page's grants."""
    if not (companion.get("enabled") is True and companion.get("local_stt") is True
            and stt in spec.BUNDLED_STT):
        raise ValueError(tr("Richte zuerst die lokale Spracherkennung und ein Modell unter „Verbindung“ ein.",
                            "Set up local speech recognition and a model in Connection first."))
    if type(voice) is not Voice or type(seconds) is not int or seconds not in _durations():
        raise ValueError(tr("Prüfe Stimme und Dauer.", "Check the voice and duration."))
    if type(full_access) is not bool or full_access and platform != "win32":
        raise ValueError(tr("Direktbefehle im Lauschmodus sind nur unter Windows verfügbar.",
                            "Direct commands in listening mode are available only on Windows."))
    args = ["listen", "--mic", "--stt", stt, "--stdio", "--lang", language(),
            "--seconds", str(seconds), *voice.args()]
    if device is not None or device_key:
        if type(device) is not int or not 0 <= device <= 999999 or not valid_device_key(device_key):
            raise ValueError(tr("Wähle das Mikrofon erneut.", "Select the microphone again."))
        args += ["--mic-device", str(device), "--mic-device-key", device_key]

    intro = tr("SkyUse hört auch im Hintergrund über „{mic}“ zu. {model} erkennt Sprache lokal. "
               "Beim Warten gibt es keine Bildschirmaufnahme und keine Eingaben.",
               "SkyUse listens through “{mic}” even in the background. {model} recognizes speech locally. "
               "While waiting, SkyUse takes no screenshots and makes no inputs."
               ).format(mic=_microphone(device, device_name), model=speech_name(stt))
    if voice.mode == "off":
        prompt = tr("Sage „{word}“ und dann deinen Auftrag. Die Sprachausgabe ist aus.",
                    "Say “{word}” and then your request. Spoken feedback is off.").format(word=voice.word)
    else:
        prompt = tr("Sage „{word}“. Nach „{answer}“ hast du {wait} Sekunden für deinen Auftrag.",
                    "Say “{word}”. After “{answer}” you have {wait} seconds to start your request."
                    ).format(word=voice.word, answer=voice.acknowledgment(language()), wait=voice.wait)
    if full_access:
        args += ["--full-access", "--activate", "--apply", "--report-owner"]
        grant = tr("Vollzugriff für diese Sitzung. Nach dem Aktivierungswort dürfen gesprochene Befehle "
                   "ohne weitere Rückfrage Apps und Ordner öffnen, Fenster wechseln, das aktive Fenster "
                   "erfassen und mit Maus und Tastatur bedienen. Auch andere Personen können Befehle geben. "
                   "Outlook kann Entwürfe im Postfach speichern. SkyUse sendet keine E-Mail.",
                   "Full access for this session. After the wake phrase, spoken commands can open apps and "
                   "folders, switch windows, capture the active window and use the mouse and keyboard without "
                   "further confirmation. Other people can give commands too. Outlook may save drafts to "
                   "your mailbox. SkyUse sends no email.")
    else:
        grant = tr("Nur Entwurf. Nur der letzte Auftrag erscheint lokal in Studio. Der Bildschirm bleibt privat. "
                   "SkyUse führt nichts aus. Du kannst den Entwurf nach dem Stopp in Live prüfen.",
                   "Draft only. Only the latest request appears locally in Studio. The screen stays private. "
                   "SkyUse takes no action. After stopping, you can review the draft in Live.")
    end = tr("Mit „Stimme und Mikrofon“ änderst du die Einstellungen vor dem Einschalten. "
             "Stopp auf der Leiste oder Esc in Studio beendet den Lauschmodus.",
             "Use “Voice and microphone” to change settings before switching on. "
             "Stop on the bar or Esc in Studio ends listening mode.")
    return spec.Plan(tuple(args), "\n\n".join((_durations()[seconds] + "  ·  " + intro, prompt, grant, end)))


class _ListenBar(tk.Toplevel):
    """Small, movable indicator. No transcript, user-defined phrase or window title."""

    def __init__(self, listener):
        s = listener.s
        super().__init__(s.root, bg=BASE, takefocus=False, highlightbackground=BLUE, highlightthickness=1)
        self.listener, self.closed = listener, False
        t, d = s.t, s.d
        try:
            # Map once, unmanaged and separate from Studio. Never lift, take focus or grab input.
            self.overrideredirect(True)
            self.attributes("-topmost", True)
            self.title("SkyUse")
            self.geometry(f"{d(372)}x{d(54)}+{max(0, (self.winfo_screenwidth()-d(372))//2)}+{d(8)}")
            end = tr("Stopp · Esc", "Stop · Esc") if s.platform == "win32" else tr("Stopp", "Stop")
            self.end = Button(self, t, end, self.stop,
                              icon="stop", kind="danger", height=38)
            self.end.pack(side="right", padx=d(7))
            self.wave = tk.Canvas(self, width=d(42), height=d(32), bg=BASE, highlightthickness=0, bd=0)
            self.wave.pack(side="left", padx=d(9))
            self.status = t.label(self, size=13, bold=True)
            self.status.pack(side="left", fill="both", expand=True)
            for widget in (self.wave, self.status):
                widget.configure(cursor="fleur")
                widget.bind("<ButtonPress-1>", self._grab_point)
                widget.bind("<B1-Motion>", self._move)
            self.protocol("WM_DELETE_WINDOW", self.stop)
            self.bind("<Escape>", self.stop)
            self.bind("<Unmap>", self._lost)
            self.bind("<Destroy>", self._lost)
            self.show(tr("Lauschmodus startet …", "Starting listening mode…"), BLUE, False)
            self.update_idletasks()
            if not self.winfo_viewable():
                raise tk.TclError("indicator_unavailable")
        except tk.TclError:
            self.close()
            raise

    def _grab_point(self, event):
        self.offset = event.x_root - self.winfo_x(), event.y_root - self.winfo_y()

    def _move(self, event):
        x = max(0, min(event.x_root - self.offset[0], self.winfo_screenwidth() - self.winfo_width()))
        y = max(0, min(event.y_root - self.offset[1], self.winfo_screenheight() - self.winfo_height()))
        self.geometry(f"+{x}+{y}")

    def show(self, text, color, mic):
        # A state icon, never a sample of the user's audio.
        t, d = self.listener.s.t, self.listener.s.d
        room = max(d(110), d(372 - 60 - 16) - self.end.winfo_reqwidth())
        size = 13 if t.f(13, True).measure(text) <= room else 11
        self.status.configure(text=text, fg=color, font=t.f(size, True), wraplength=room)
        self.wave.delete("all")
        for i, h in enumerate((3, 7, 12, 6, 9, 4, 2) if mic else (1,) * 7):
            x = d(3 + 6*i)
            self.wave.create_line(x, d(16-h), x, d(16+h), fill=GREEN if mic else color,
                                  width=max(2, d(3)), capstyle="round")

    def stop(self, *_):
        if not self.closed and self.listener.bar is self:
            self.listener.stop()
        return "break"

    def _lost(self, event):
        if event.widget is self:
            self.stop()

    def close(self):
        if not self.closed:
            self.closed = True
            if self.winfo_exists():
                self.destroy()


class Listener:
    def __init__(self, studio):
        self.s = studio
        self.full = tk.BooleanVar(studio.root)
        self.seconds = 0
        self.bar = self.owner = None
        self.authorized, self.last_activation = False, 0
        self.result = {}
        self.draft = self.tail = self.last_feedback = ""

    def render(self):
        s, t, d = self.s, self.s.t, self.s.d
        card = s.card(151, pad=15)
        row = s.row(card, 42, 4)
        self.action = Button(row, t, tr("Einschalten", "Switch on"), self.submit,
                             kind="primary", icon="mic", height=41, size=14)
        self.action.pack(side="right")
        self.stop_button = Button(row, t, tr("Stopp · Esc", "Stop · Esc"), self.stop,
                                  kind="danger", icon="stop", height=41)
        self.stop_button.pack(side="right", padx=d(10))
        self.state = t.label(row, tr("Lauschmodus aus", "Listening mode off"), 17, TEXT, True)
        self.state.pack(side="left", fill="x", expand=True)
        row = s.row(card, 35, 2)
        self.voice_button = Button(row, t, tr("Stimme und Mikrofon", "Voice and microphone"),
                                   s.live.voice_settings, kind="link", height=32)
        self.voice_button.pack(side="right")
        self.wake_label = t.label(row, size=14, color=BLUE, bold=True)
        self.wake_label.pack(side="left", fill="x", expand=True)
        row = s.row(card, 33)
        settings = Button(row, t, tr("Verbindung", "Connection"), lambda: s.go("settings"),
                          kind="link", height=31)
        settings.pack(side="right")
        self.source = t.label(row, size=13, color=MUTED)
        self.source.pack(side="left", fill="x", expand=True)
        self.voice_changed()
        self.locked = [self.action, self.voice_button, settings]

        card = s.card(169, pad=15)
        row = s.row(card, 36, 7)
        t.label(row, tr("Dauer", "Duration"), 16, TEXT, True).pack(side="left", padx=(0, d(20)))
        self.times = {}
        for value, label in _durations().items():
            button = Button(row, t, label, lambda v=value: self.duration(v),
                            kind="segment", active=self.seconds == value, height=35)
            button.pack(side="left", padx=(0, d(7)))
            self.times[value] = button
            self.locked.append(button)
        row = s.row(card, 27, 4)
        if s.platform == "win32":
            self.permission = t.check(row, tr("Vollzugriff für Direktbefehle in dieser Sitzung",
                                              "Full access for direct commands this session"), self.full)
            self.permission.command = self.toggle_permission
            self.permission.pack(side="left")
            self.locked.append(self.permission)
        else:
            t.label(row, tr("Nur Entwurf · Direktbefehle sind unter Windows verfügbar.",
                            "Draft only · Direct commands are available on Windows."), 14, BLUE, True).pack(side="left")
        self.scope = t.label(card, color=MUTED, wraplength=d(700))
        self.scope.pack(fill="x")
        self.scope_hint()
        t.label(card, tr("Beim Warten bleiben Bildschirm, Maus und Tastatur unberührt.",
                         "While waiting, SkyUse leaves the screen, mouse and keyboard alone."),
                13, MUTED).pack(fill="x", pady=(d(5), 0))

        card = s.card(161, bottom=0, pad=15)
        row = s.row(card, 35, 5)
        self.review_button = Button(row, t, tr("In Live prüfen", "Review in Live"), self.review,
                                    height=34, icon="arrow")
        self.review_button.pack(side="right")
        self.clear_button = Button(row, t, tr("Verwerfen", "Discard"), self.discard, height=34, kind="link")
        self.clear_button.pack(side="right", padx=d(8))
        t.label(row, tr("Letzter Entwurf", "Latest draft"), 16, TEXT, True).pack(side="left")
        row = s.row(card, 60, 7)
        self.preview = tk.Text(row, height=3, width=1, wrap="word", exportselection=False,
                               font=t.f(13), fg=TEXT, bg=FIELD, highlightthickness=0, bd=0,
                               relief="flat", padx=d(8), pady=d(4), state="disabled")
        scroll = ttk.Scrollbar(row, command=self.preview.yview)
        preview = self.preview
        def fit_scrollbar(*_):
            if not preview.winfo_ismapped():
                return
            # A wrapped paragraph initially reports one logical line on Tk 8.6.
            preview.count("1.0", "end", "update", "displaylines")
            first, last = preview.yview()
            if first <= 0.0 and last >= 1.0:
                scroll.pack_forget()
            elif not scroll.winfo_manager():
                scroll.pack(side="right", fill="y", before=preview)
            scroll.set(first, last)
        preview.configure(yscrollcommand=scroll.set)
        preview.bind("<Configure>", fit_scrollbar)
        preview.bind("<Map>", fit_scrollbar)
        preview.bind("<<DraftChanged>>", fit_scrollbar)
        self.preview.pack(side="left", fill="both", expand=True)
        self._display_draft()
        t.label(card, tr("Stopp drücken, dann in Live prüfen. Erst dort kannst du einen KI-Auftrag starten.",
                         "Press Stop, then review in Live. You can start an AI request there."),
                13, MUTED).pack(fill="x")

    def voice_changed(self):
        if self.s.page != "listen" or not hasattr(self, "wake_label") or not self.wake_label.winfo_exists():
            return
        live, s = self.s.live, self.s
        voice = live.voice
        parts = [tr("Sag „{}“", "Say “{}”").format(voice.word)]
        if voice.mode != "off":
            parts.append(voice.acknowledgment(language()))
        parts.append(tr("Auftrag sagen", "Speak your request"))
        # Keep the final prompt visible even with long, user-defined phrases.
        face = s.t.f(14, True)
        line = "  →  ".join(parts)
        while face.measure(line) > s.d(480):
            index = max(range(len(parts) - 1), key=lambda i: face.measure(parts[i]))
            if len(parts[index]) < 5:
                break
            parts[index] = parts[index][:-4] + "…"
            line = "  →  ".join(parts)
        self.wake_label.configure(text=line)
        if s.companion.get("enabled") and s.companion.get("local_stt") and s.stt.get() in spec.BUNDLED_STT:
            mic = _microphone(live.device, live.device_name)
            self.source.configure(text=speech_name(s.stt.get()) + "   ·   " + mic, fg=MUTED)
        else:
            self.source.configure(text=tr("Unter „Verbindung“ lokale Sprache und Sprachmodell einrichten.",
                                          "Set up local speech and a speech model in Connection."), fg=WARN)

    def duration(self, value):
        if not self.s.job:
            self.seconds = value
            for seconds, button in self.times.items():
                button.active = seconds == value
                button.draw()

    def toggle_permission(self):
        if not self.s.job and self.s.platform == "win32":
            self.full.set(not self.full.get())
            self.scope_hint()

    def scope_hint(self):
        if self.full.get():
            text = tr("Befehle können Apps und Ordner öffnen, das aktive Fenster sehen und darin Eingaben machen.",
                      "Commands can open apps and folders, see the active window and send input to it.")
        else:
            text = tr("Nur der letzte Auftrag erscheint lokal als Entwurf. SkyUse führt nichts aus.",
                      "Only your latest request appears here as a local draft. SkyUse takes no action.")
        self.scope.configure(text=text, fg=WARN if self.full.get() else MUTED)

    def _display_draft(self):
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", self.draft)
        self.preview.configure(state="disabled")
        self.preview.event_generate("<<DraftChanged>>")
        self.review_button.set_enabled(bool(self.draft) and not self.s.job)
        self.clear_button.set_enabled(bool(self.draft) and not self.s.job)

    def discard(self):
        if not self.s.job:
            self.draft = ""
            self._display_draft()

    def review(self):
        s = self.s
        if not self.draft or s.page != "listen" or s.job or s.closing:
            return
        if not spec.supports_pilot(s.platform):
            s.note(tr("Live benötigt Windows, macOS oder eine X11-Sitzung.",
                      "Live requires Windows, macOS or an X11 session."), WARN)
            return
        prior = s.live.text.get()
        if prior and prior != self.draft and not s.ask(
                tr("Auftrag ersetzen", "Replace request"),
                tr("Den vorhandenen Text in Live durch diesen Entwurf ersetzen?",
                   "Replace the existing text in Live with this draft?")):
            return
        s.live.reset()
        s.live.text.set(self.draft)
        self.draft = ""
        s.go("live")

    def busy(self, busy):
        for button in self.locked:
            button.set_enabled(not busy)
        running = busy and self.s.operation == "listen"
        self.stop_button.set_enabled(running)
        self.review_button.set_enabled(not busy and bool(self.draft))
        self.clear_button.set_enabled(not busy and bool(self.draft))
        if running:
            self.state.configure(text=tr("Lauschmodus startet …", "Starting listening mode…"), fg=BLUE)

    def submit(self, *_):
        s, live = self.s, self.s.live
        if s.page != "listen" or s.job or s.closing or self.bar:
            return "break"
        try:
            plan = listen_plan(platform=s.platform, companion=s.companion, stt=s.stt.get().strip(),
                               voice=live.voice, device=live.device, device_name=live.device_name,
                               device_key=live.device_key, full_access=self.full.get(), seconds=self.seconds)
        except ValueError as exc:
            s.note(str(exc), WARN)
            return "break"
        if self.draft and not s.ask(tr("Entwurf verwerfen?", "Discard draft?"),
                                    tr("Beim Neustart geht der aktuelle Entwurf verloren. Fortfahren?",
                                       "Restarting clears the current draft. Continue?")):
            return "break"
        if not s.ask(tr("Lauschmodus einschalten?", "Switch on listening mode?"), plan.disclosure):
            return "break"
        if s.job or s.closing or s.page != "listen":
            return "break"
        try:
            self.bar = _ListenBar(self)
        except tk.TclError:
            s.note(tr("Die Stoppleiste ist nicht verfügbar. Das Mikrofon bleibt aus.",
                      "The stop bar is unavailable. The microphone stays off."), WARN)
            return "break"
        self.result = {}
        self.authorized, self.last_activation = "--full-access" in plan.args, 0
        self.tail = self.last_feedback = ""
        s.run(plan.args, tr("Lauschmodus", "Listening mode"), self.finished)
        if s.job is not None and s.operation == "listen":
            self.owner = s.job
            self.draft = ""
            self._display_draft()
        else:
            self._release()
            s.render()
        return "break"

    def _owns_job(self):
        return self.owner is not None and self.owner is self.s.job and self.s.operation == "listen"

    def stop(self):
        if self._owns_job() and not self.owner.stopping:
            self.s.stop()
        return "break"

    def _release(self):
        bar, self.bar = self.bar, None
        self.owner, self.authorized, self.last_activation = None, False, 0
        self.tail = self.last_feedback = ""
        self.full.set(False)
        self.s.live.device = None
        self.s.live.device_key = self.s.live.device_name = ""
        if bar:
            bar.close()

    def reset(self):
        self.stop()
        self._release()
        self.draft, self.result = "", {}
        self.seconds = 0

    def dispose(self):
        self.reset()

    def _activate(self, payload):
        # A status event cannot grant access. At most one focus reply per new command.
        request, owner = payload.get("requests"), payload.get("owner")
        if (self.authorized and self.s.platform == "win32" and payload.get("full_access") is True
                and type(request) is int and request > self.last_activation
                and type(owner) is int and 0 < owner < 0xffffffff):
            self.last_activation = request
            return self.owner.grant_focus(owner)
        return False

    def receive(self, chunk):
        if not self._owns_job() or self.result:
            return
        lines = (self.tail + chunk).split("\n")
        self.tail = lines.pop()
        # A JSON line can contain up to 1,024 escaped Unicode characters.
        if len(self.tail) > 16384:
            self.tail = ""
            self.stop()
            return
        for line in lines:
            try:
                payload = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(payload, dict) or payload.get("event") != "listen":
                continue
            status = payload.get("status")
            if status in ("stopped", "error") and payload.get("outcome") == status:
                payload.pop("draft", None)
                self.result, self.tail = payload, ""
                return
            if self.owner.stopping:
                continue
            if status not in ("listening", "working", "applied", "needs_input", "unverified",
                              "activating", "draft", "error", "stopped"):
                continue
            if (payload.get("full_access") is True and not self.authorized
                    or status == "activating" and not self._activate(payload)):
                self.stop()
                continue
            if status == "draft":
                value = payload.get("draft")
                if (self.authorized or type(value) is not str or len(value) > 1024
                        or not value.strip() or not value.isprintable()):
                    continue
                self.draft = value
                self._display_draft()
            self._status(status, payload)

    def _status(self, status, payload):
        label = status_text(status)
        color = WARN if status in ("error", "unverified", "needs_input") else BLUE
        mic = status == "listening" and payload.get("mic") is True
        if status == "listening":
            label = speech_status(payload, self.s.live.voice.word) or tr("Lauschmodus an", "Listening mode on")
            if payload.get("mic_stage") == "quiet" and not payload.get("awaiting_command"):
                label = tr("Warte auf Aktivierungswort", "Waiting for wake phrase")
            color = GREEN if mic else BLUE
        elif status == "draft":
            label = tr("Entwurf in Studio", "Draft in Studio")
        self.state.configure(text=label, fg=color)
        if self.bar:
            if (status == "listening" and payload.get("mic_stage") == "listening"
                    and payload.get("awaiting_command") is not True):
                label = tr("Warte auf Aktivierungswort", "Waiting for wake phrase")
            self.bar.show(label, color, mic)
        message = feedback(payload)
        if payload.get("reason") == "unsupported_request":
            message = tr("Für diesen Auftrag nutze Live mit einem Planer.",
                         "For this request, use Live with a planner.")
        if message and message != self.last_feedback:
            self.s.note(message, WARN if color == WARN or payload.get("voice_notice") else BLUE)
            self.last_feedback = message
        elif status == "working":
            self.last_feedback = ""

    def ended(self, result):
        self._release()
        if not self.s.closing and self.s.page == "listen":
            self.s.render()

    def finished(self, result):
        if result.get("effect_unknown") or result.get("check_effect_before_retry"):
            self.s.note(tr("Lauschmodus aus. Prüfe das Ergebnis vor dem nächsten Versuch.",
                           "Listening mode off. Check the result before trying again."), WARN)
        else:
            self.s.note(tr("Lauschmodus aus. Alle Freigaben sind zurückgesetzt.",
                           "Listening mode off. All permissions have been reset."))
