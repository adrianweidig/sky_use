"""Studio controls for one explicitly approved, local listening process."""
from __future__ import annotations

import json
from dataclasses import replace
import tkinter as tk
from tkinter import ttk

from . import studio_choices, studio_commands as spec
from . import studio_heard
from .live_voice import Voice
from .microphone import valid_device_key
from .studio_i18n import language, tr
from .studio_live import decision_notice, feedback, quick_prompt, show_feedback, speech_status, status_text, wake_wait
from .studio_theme import BASE, BLUE, FIELD, GREEN, MUTED, PINK, TEXT, WARN, Button


def _durations():
    return {0: tr("Bis zum Stopp", "Until stopped"), 600: tr("10 Minuten", "10 minutes"),
            3600: tr("1 Stunde", "1 hour")}


def _microphone(device, name):
    if device is None:
        return tr("Standardmikrofon", "Default microphone")
    return " ".join(str(name).split())[:110] or tr("Eingang {}", "Input {}").format(device)


def listen_plan(*, platform, companion, stt, voice, device=None, device_key="", device_name="",
                full_access=False, seconds=0, personal=False, decider="local"):
    """Keep the disclosure and the command together. Never inherit another page's grants."""
    if not (companion.get("enabled") is True and companion.get("local_stt") is True
            and stt in spec.BUNDLED_STT):
        raise ValueError(tr("Richte zuerst die lokale Spracherkennung und ein Modell unter „Verbindung“ ein.",
                            "Set up local speech recognition and a model in Connection first."))
    if type(voice) is not Voice or type(seconds) is not int or seconds not in _durations() or type(personal) is not bool:
        raise ValueError(tr("Prüfe Stimme und Dauer.", "Check the voice and duration."))
    if type(full_access) is not bool or full_access and platform != "win32":
        raise ValueError(tr("Direktbefehle ohne Bildschirmfreigabe gibt es nur unter Windows.",
                            "Voice-only direct commands are available only on Windows."))
    if personal:
        voice = replace(voice, alternate="")
    args = ["listen", "--mic", "--stt", stt, "--stdio", "--lang", language(),
            "--seconds", str(seconds), *voice.args()]
    if personal:
        args.append("--personal-wake")
    if device is not None or device_key:
        if type(device) is not int or not 0 <= device <= 999999 or not valid_device_key(device_key):
            raise ValueError(tr("Wähle das Mikrofon erneut.", "Select the microphone again."))
        args += ["--mic-device", str(device), "--mic-device-key", device_key]

    intro = tr("SkyUse hört auch im Hintergrund über „{mic}“ zu. Die Spracherkennung läuft lokal. "
               "Beim Warten gibt es keine Bildschirmaufnahme und keine Eingaben.",
               "SkyUse listens through “{mic}” even in the background. Speech recognition runs on this device. "
               "While waiting, SkyUse takes no screenshots and makes no inputs."
               ).format(mic=_microphone(device, device_name))
    if voice.mode == "off":
        prompt = tr("Sage „{word}“ und dann deinen Auftrag. Die Sprachausgabe ist aus.",
                    "Say “{word}” and then your request. Spoken feedback is off.").format(word=voice.word)
    else:
        prompt = tr("Sage „{word}“. Nach „{answer}“ hast du {wait} Sekunden für deinen Auftrag.",
                    "Say “{word}”. After “{answer}” you have {wait} seconds to start your request."
                    ).format(word=voice.word, answer=voice.acknowledgment(language()), wait=voice.wait)
    if voice.alternate:
        prompt += " " + tr("Auch „{}“ allein aktiviert SkyUse.", "“{}” alone also wakes SkyUse.").format(voice.alternate)
    if personal:
        prompt = quick_prompt(voice, stt) + " " + tr(
            "Alternativ startet „Sprechen“ in der Stoppleiste einen einzelnen Auftrag ohne Weckwort.",
            "Alternatively, use Speak on the stop bar for a single request without the wake phrase.")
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
    end = tr("Stopp auf der Leiste oder Esc in Studio beendet die Sitzung.",
             "Stop on the bar or Esc in Studio ends the session.")
    if full_access and decider == "skyuse":
        args += ["--decider", "skyuse"]
        grant += " " + decision_notice()
    elif full_access and decider != "local":
        raise ValueError(tr("Wähle unter „Verbindung“ die integrierten Regeln oder ein lokales Modell.",
                            "Choose built-in rules or a local model in Connection."))
    return spec.Plan(tuple(args), "\n\n".join((_durations()[seconds] + "    " + intro,
                                               prompt, grant, studio_heard.disclosure(), end)))


class _ListenBar(tk.Toplevel):
    """Small, movable indicator. No transcript, user-defined phrase or window title."""

    def __init__(self, listener, *, full_access):
        s = listener.s
        super().__init__(s.root, bg=BASE, takefocus=False, highlightbackground=BLUE, highlightthickness=1)
        self.listener, self.closed = listener, False
        t, d = s.t, s.d
        try:
            # Map once, unmanaged and separate from Studio. Never lift, take focus or grab input.
            self.overrideredirect(True)
            self.attributes("-topmost", True)
            self.title("SkyUse")
            self.turn = None
            self.geometry(f"{d(490)}x{d(66)}+{max(0, (self.winfo_screenwidth()-d(490))//2)}+{d(8)}")
            end = tr("Stopp (Esc)", "Stop (Esc)") if s.platform == "win32" else tr("Stopp", "Stop")
            self.end = Button(self, t, end, self.stop,
                              icon="stop", kind="danger", height=38)
            self.end.pack(side="right", padx=d(7))
            self.talk = Button(self, t, tr("Sprechen", "Speak"), self._talk,
                               kind="primary", height=38, width=112)
            self.talk.set_enabled(False)
            self.wave = tk.Canvas(self, width=d(42), height=d(32), bg=BASE, highlightthickness=0, bd=0)
            self.wave.pack(side="left", padx=d(9))
            # Show only the scope from the approved launch arguments. Neither
            # later checkbox edits nor a worker event can change this label.
            self.caption = tk.Frame(self, bg=BASE)
            self.caption.pack(side="left", fill="x", expand=True)
            title = tr("Vollzugriff", "Full access") if full_access else tr("Nur Entwurf", "Draft only")
            self.scope = t.label(self.caption, title, size=11, bold=True, color=WARN if full_access else MUTED)
            self.scope.pack(fill="x")
            self.status = t.label(self.caption, size=13, bold=True)
            self.status.pack(fill="x")
            for widget in (self.wave, self.scope, self.status):
                widget.configure(cursor="fleur")
                widget.bind("<ButtonPress-1>", self._grab_point)
                widget.bind("<B1-Motion>", self._move)
            self.protocol("WM_DELETE_WINDOW", self.stop)
            self.bind("<Escape>", self.stop)
            self.bind("<Unmap>", self._lost)
            self.bind("<Destroy>", self._lost)
            self.show(tr("Mikrofon startet …", "Starting microphone…"), BLUE, False)
            self.update_idletasks()
            if not self.winfo_viewable():
                raise tk.TclError("indicator_unavailable")
        except tk.TclError:
            self.close()
            raise

    def can_talk(self, turn):
        if type(turn) is int and 0 < turn < 2**31:
            if not self.talk.winfo_manager():
                self.talk.pack(side="right", before=self.wave)
            self.turn = turn
        else:
            self.turn = None
        self.talk.set_enabled(self.turn is not None)

    def _talk(self):
        turn = self.turn
        self.can_talk(None)
        if (turn and not self.closed and self.listener.bar is self
                and self.listener._owns_job() and not self.listener.owner.stopping):
            self.listener.owner.request_wake(turn)

    def _grab_point(self, event):
        self.offset = event.x_root - self.winfo_x(), event.y_root - self.winfo_y()

    def _move(self, event):
        x = max(0, min(event.x_root - self.offset[0], self.winfo_screenwidth() - self.winfo_width()))
        y = max(0, min(event.y_root - self.offset[1], self.winfo_screenheight() - self.winfo_height()))
        self.geometry(f"+{x}+{y}")

    def show(self, text, color, mic):
        # A state icon, never a sample of the user's audio.
        if getattr(self, "_shown", None) == (text, color, mic):
            return
        self._shown = text, color, mic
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
        self.bar = self.owner = self.profile = None
        self.pattern = None
        self.running_personal = False
        self.authorized, self.last_activation = False, 0
        self.running_voice = None
        self.result = {}
        self.draft = self.tail = self.last_feedback = ""
        self.voice_feedback = False

    def render(self):
        from .studio_listen_fields import Profile
        s, t, d = self.s, self.s.t, self.s.d
        if s.auto_status and s.companion.get("local_stt"):
            from .studio_discovery import start_scan
            start_scan(s)
        if self.profile is None:
            self.profile = Profile(self)
        self.profile.render()
        self.voice_button = self.profile.advanced
        self.locked = []
        # Leave room for a two-line access disclosure at the smallest window size.
        card = s.card(158, pad=17)

        def group(caption):
            row = s.row(card, 37, 6)
            heading = t.label(row, caption, 14, TEXT, True, width=1)
            heading.place(relheight=1, width=d(152))
            track = tk.Frame(row, bg=FIELD, padx=d(3))
            track.pack(side="left", fill="y", padx=(d(160), 0))
            return track

        def segment(track, title, action, active):
            control = Button(track, t, title, action, kind="segment", active=active, height=31)
            control.pack(side="left", pady=d(3))
            self.locked.append(control)
            return control

        track = group(tr("Dauer", "Duration"))
        self.times = {value: segment(track, label, lambda v=value: self.duration(v), self.seconds == value)
                      for value, label in _durations().items()}
        track = group(tr("Zugriff", "Access"))
        self.modes = {False: segment(track, tr("Nur Entwurf", "Draft only"),
                                     lambda: self.access(False), not self.full.get())}
        if s.platform == "win32":
            self.modes[True] = segment(track, tr("Vollzugriff", "Full access"),
                                       lambda: self.access(True), self.full.get())
        self.scope = t.label(card, size=12, color=MUTED, wraplength=d(555))
        self.scope.pack(fill="x", padx=(d(160), 0))
        self.scope_hint()

        card = s.card(125, bottom=0, pad=15)
        self.header = row = s.row(card, 43, 7)
        ready = studio_choices.speech_step(s) == "ready"
        self.action = Button(row, t, tr("Einschalten", "Switch on") if ready else
                             tr("Sprache einrichten", "Set up speech"), self.submit,
                             kind="primary", icon="mic" if ready else "settings", height=41, size=14)
        self.stop_button = Button(row, t, tr("Stopp (Esc)", "Stop (Esc)"), self.stop,
                                  kind="danger", icon="stop", height=41)
        self.action.pack(side="right")
        self.locked.append(self.action)
        self.review_button = Button(row, t, tr("In Live prüfen", "Review in Live"), self.review,
                                    height=34, icon="arrow")
        self.clear_button = Button(row, t, tr("Verwerfen", "Discard"), self.discard, height=34, kind="link")
        self.state = t.label(row, tr("Mikrofon aus", "Microphone off"), 17, TEXT, True, width=1)
        self.state.pack(side="left", fill="x", expand=True)
        self.message = t.label(card, size=13, color=MUTED, wraplength=d(685))
        self.message.pack(fill="x", pady=(d(4),0))
        self.heard_row = studio_heard.HeardRow(card, s, lambda: None)
        row = self.draft_row = s.row(card, 45)
        from . import studio_words
        self.word_check = Button(row, t, studio_words.check_label(), lambda: studio_words.review(s, listener=self),
                                 height=32, kind="link")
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

    def accept_voice(self, voice):
        if self.profile:
            self.profile.sync(voice)

    def voice_changed(self):
        if self.profile and self.profile.visible():
            if self.profile.saved != self.s.live.voice:
                self.profile.sync(self.s.live.voice)
            self.profile.menu.sync()

    def setup(self):
        studio_choices.setup_speech(self.s)

    def speech_changed(self):
        # A scan can finish during typing. Keep the entries, focus and open device list intact.
        if self.s.job or self.s.page != "listen":
            return
        ready = studio_choices.speech_step(self.s) == "ready"
        self.action.icon = "mic" if ready else "settings"
        self.action.text = (tr("Einschalten", "Switch on") if ready else
                            tr("Sprache einrichten", "Set up speech"))
        self.action.configure(width=self.action.face.measure(self.action.text) + self.s.d(56))
        self.action.draw()
        self._display_session()

    def access(self, full):
        if self.full.get() != full:
            self.toggle_permission()

    def _mode(self):
        if not hasattr(self, "modes"):
            return
        for full, button in self.modes.items():
            button.active = full == self.full.get()
            button.draw()

    def _display_session(self):
        if not hasattr(self, "message"):
            return
        s, d = self.s, self.s.d
        running = bool(s.job and s.operation == "listen")
        self.action.pack_forget()
        self.stop_button.pack_forget()
        self.review_button.pack_forget()
        self.clear_button.pack_forget()
        self.word_check.pack_forget()
        (self.stop_button if running else self.action).pack(side="right")
        if running:
            self.message.pack_forget()
            self.draft_row.pack_forget()
            self.heard_row.pack(fill="x")
            return
        self.heard_row.pack_forget()
        if self.draft:
            self.message.pack_forget()
            self.draft_row.pack(fill="x")
            self.state.configure(text=tr("Letzter Entwurf", "Latest draft"), fg=TEXT)
            self.review_button.pack(side="right", padx=(0,d(10)))
            self.clear_button.pack(side="right", padx=(0,d(8)))
            self.word_check.pack(side="right", before=self.preview)
            return
        self.draft_row.pack_forget()
        self.message.pack(fill="x", pady=(d(4),0))
        self.state.configure(text=tr("Mikrofon aus", "Microphone off"), fg=TEXT)
        step = studio_choices.speech_step(s)
        if step == "ready":
            label = tr("SkyUse hört erst nach deiner Bestätigung zu. Beim Warten bleibt der Bildschirm privat.",
                       "Listening starts after you confirm. Your screen stays private while SkyUse waits.")
        elif step == "checking":
            label = tr("Lokale Spracherkennung wird geprüft.", "Checking local speech recognition.")
        else:
            label = tr("Richte die lokale Spracherkennung ein, um mit SkyUse zu sprechen.",
                       "Set up local speech recognition to talk to SkyUse.")
        self.message.configure(text=label)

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
        self._mode()
        if self.full.get():
            text = tr("Befehle können Apps und Ordner öffnen, das aktive Fenster sehen und darin Eingaben machen.",
                      "Commands can open apps and folders, see the active window and send input to it.")
        else:
            text = tr("Nur der letzte Auftrag erscheint lokal als Entwurf. SkyUse führt nichts aus.",
                      "Only your latest request appears here as a local draft. SkyUse takes no action.")
        self.scope.configure(text=text, fg=WARN if self.full.get() else MUTED)

    def _display_draft(self):
        self._display_session()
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
        if self.profile:
            self.profile.busy(busy)
        self._display_session()
        for button in self.locked:
            button.set_enabled(not busy)
        running = busy and self.s.operation == "listen"
        self.stop_button.set_enabled(running)
        self.review_button.set_enabled(not busy and bool(self.draft))
        self.clear_button.set_enabled(not busy and bool(self.draft))
        if running:
            self.state.configure(text=tr("Mikrofon startet …", "Starting microphone…"), fg=BLUE)

    def submit(self, *_):
        s, live = self.s, self.s.live
        if s.page != "listen" or s.job or s.closing or self.bar or self.pattern:
            return "break"
        if studio_choices.speech_step(s) != "ready":
            self.setup()
            return "break"
        voice = self.profile.read() if self.profile else live.voice
        if voice is None:
            return "break"
        personal = bool(self.profile and self.profile.uses_pattern(voice))
        try:
            plan = listen_plan(platform=s.platform, companion=s.companion, stt=s.stt.get().strip(),
                               voice=voice, device=live.device, device_name=live.device_name,
                               device_key=live.device_key, full_access=self.full.get(), seconds=self.seconds,
                               personal=personal, decider=s.decider.get() if hasattr(s, "decider") else "local")
        except ValueError as exc:
            s.note(str(exc), WARN)
            return "break"
        if self.draft and not s.ask(tr("Entwurf verwerfen?", "Discard draft?"),
                                    tr("Beim Neustart geht der aktuelle Entwurf verloren. Fortfahren?",
                                       "Restarting clears the current draft. Continue?")):
            return "break"
        if not s.ask(tr("Mikrofon einschalten?", "Turn on the microphone?"), plan.disclosure):
            return "break"
        if s.job or s.closing or s.page != "listen":
            return "break"
        try:
            self.bar = _ListenBar(self, full_access="--full-access" in plan.args)
        except tk.TclError:
            s.note(tr("Die Stoppleiste ist nicht verfügbar. Das Mikrofon bleibt aus.",
                      "The stop bar is unavailable. The microphone stays off."), WARN)
            return "break"
        self.result = {}
        self.running_voice = voice
        self.running_personal = personal
        self.authorized, self.last_activation = "--full-access" in plan.args, 0
        self.tail = self.last_feedback = ""
        s.run(plan.args, tr("Nur Stimme", "Voice only"), self.finished)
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
        if hasattr(self, "heard_row") and self.heard_row.winfo_exists():
            self.heard_row.update_text("")
        bar, self.bar = self.bar, None
        self.owner, self.authorized, self.last_activation = None, False, 0
        self.running_voice = None
        self.running_personal = False
        self.tail = self.last_feedback = ""
        self.voice_feedback = False
        self.full.set(False)
        self.s.live.device = None
        self.s.live.device_key = self.s.live.device_name = ""
        if bar:
            bar.close()

    def reset(self):
        if self.pattern:
            self.pattern.close()
        if self.profile:
            self.profile.close()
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
        if len(self.tail) > 16384 or any(len(line) > 16384 for line in lines):
            self.tail = ""
            self.stop()
            return
        for line in lines:
            try:
                payload = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(payload, dict):
                continue
            if payload.get("event") in ("heard", "wake_match"):
                if not self.owner.stopping:
                    self.heard_row.receive(payload)
                continue
            if payload.get("event") != "listen":
                continue
            status = payload.get("status")
            if status in ("stopped", "error") and payload.get("outcome") == status:
                self.result, self.tail = studio_heard.summary(payload), ""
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
        if status == "needs_input" and payload.get("reason") == "vision_needs_view":
            label = tr("Bildfrage in Live stellen", "Ask about the image in Live")
        if status == "listening":
            label = speech_status(payload, (self.running_voice or self.s.live.voice).word) or tr("Warte auf das Aktivierungswort", "Waiting for wake phrase")
            color = GREEN if mic and not wake_wait(payload) else BLUE
            if payload.get("voice_notice") == "speech_unavailable":
                color = WARN
        elif status == "draft":
            label = tr("Entwurf in Studio", "Draft in Studio")
        self.state.configure(text=label, fg=color)
        if self.bar:
            if self.running_personal:
                self.bar.can_talk(payload.get("wake_turn") if mic and not payload.get("awaiting_command") else None)
            self.bar.show(label, color, mic)
        message = feedback(payload)
        if payload.get("reason") == "unsupported_request":
            message = tr("Für diesen Auftrag nutze Live mit einem Planer.",
                         "For this request, use Live with a planner.")
        show_feedback(self, payload, color, message)
        if status == "working" and not message:
            self.last_feedback = ""

    def ended(self, result):
        self._release()
        if not self.s.closing and self.s.page == "listen":
            self.s.render()

    def finished(self, result):
        if result.get("reason") == "wake_profile_unavailable":
            self.s.note(tr("Das Klangmuster ist nicht verfügbar. Lerne das Wort erneut ein.",
                           "The sound pattern is unavailable. Teach the phrase again."), WARN)
        elif result.get("reason") == "speech_unavailable":
            self.s.note(tr("Die Antwort war nicht hörbar. Prüfe Stimme und Lautsprecher.",
                           "The reply could not play. Check the voice and speakers."), WARN)
        elif result.get("effect_unknown") or result.get("check_effect_before_retry"):
            self.s.note(tr("Mikrofon aus. Prüfe das Ergebnis vor dem nächsten Versuch.",
                           "Microphone off. Check the result before trying again."), WARN)
        else:
            self.s.note(tr("Mikrofon aus. Alle Freigaben sind zurückgesetzt.",
                           "Microphone off. All permissions have been reset."))
