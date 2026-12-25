"""Local Live speech preferences. Device selection never grants microphone access."""
from __future__ import annotations

from collections import Counter
import json
import queue
from time import monotonic
import tkinter as tk
from tkinter import ttk

from . import live_voice
from .microphone import valid_device_key
from .studio_commands import BUNDLED_STT
from .studio_i18n import LANGUAGES, language, tr
from .studio_theme import BASE, BLUE, CARD, FIELD, GREEN, LINE, MUTED, PINK, SELECT, TEXT, WARN, Button


_LANGS = {**LANGUAGES, "it": "Italiano", "nl": "Nederlands", "pl": "Polski"}


def _hint(model):
    if model == "canary:180m-flash":
        return tr("Canary nutzt die Auswahl für Deutsch, Englisch, Spanisch und Französisch.",
                  "Canary uses this setting for German, English, Spanish and French.")
    if model in BUNDLED_STT:
        return tr("{model} erkennt die Sprache selbst. Die Auswahl bleibt für andere Modelle gespeichert.",
                  "{model} detects the language. Your choice is saved for other models.").format(
                      model=model.split(":")[0].title())
    return tr("Wähle unter „Verbindung“ ein lokales Sprachmodell.",
              "Choose a local speech model in Connection.")


def _catalog(data):
    """Keep distinct, usable identities. An ambiguous installed name cannot select a voice."""
    if not isinstance(data, dict) or not all(isinstance(data.get(key), list) for key in ("voices", "inputs")):
        raise ValueError("invalid catalog")
    voices = [(item["name"], item["language"]) for item in data["voices"][:256]
              if isinstance(item, dict) and live_voice.safe_line(item.get("name"), 140)
              and live_voice.safe_line(item.get("language"), 3)]
    counts = Counter(name for name, _ in voices)
    names = {name: _LANGS.get(code, code) + " · " + name for name, code in voices if counts[name] == 1}
    inputs = [item for item in data["inputs"][:128] if isinstance(item, dict)
              and type(item.get("index")) is int and 0 <= item["index"] <= 999999
              and live_voice.safe_line(item.get("name"), 110) and live_voice.safe_line(item.get("host"), 36)]
    counts = Counter(item["index"] for item in inputs)
    devices = {(item["index"], item["key"]): f"{item['host']} · {item['name']}"
               for item in inputs if counts[item["index"]] == 1 and valid_device_key(item.get("key"))}
    return names, devices


def open_dialog(live):
    if live.s.job or live.s.closing:
        return
    dialog = getattr(live, "voice_dialog", None)
    if dialog is not None:
        dialog.lift()
        return
    live.voice_dialog = _Dialog(live)
    live.voice_dialog.start()


class _Choice:
    """A read-only menu with stable values independent of translated or truncated labels."""
    def __init__(self, parent, theme, options, value):
        self.box = ttk.Combobox(parent, style="SkyUseVoice.TCombobox", font=theme.f(13), width=1,
                                height=8, state="readonly", exportselection=False, takefocus=True)
        self.box.pack(fill="x")
        self.replace(options, value)

    def replace(self, options, value):
        self.keys = tuple(options)
        self.box.configure(values=tuple(options.values()))
        self.box.current(self.keys.index(value))

    def get(self):
        index = self.box.current()
        if index < 0:
            raise ValueError("missing selection")
        return self.keys[index]


class _Dialog(tk.Toplevel):
    def __init__(self, live):
        self.live, self.s = live, live.s
        self.t, self.d = self.s.t, self.s.d
        self.job = self.timer = None
        self.closed = False
        root = self.s.root
        super().__init__(root, bg=BASE)
        self.withdraw()
        self.transient(root)
        self.title(tr("Sprache in Live", "Voice in Live") + " · SkyUse")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self.close)
        self.bind("<Destroy>", self._destroyed)
        modifier = "Command" if self.s.platform == "darwin" else "Control"
        self.bind(f"<{modifier}-Return>", self.save)
        self._layout()
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.minsize(w, h)
        x = root.winfo_rootx() + (root.winfo_width() - w) // 2
        y = root.winfo_rooty() + (root.winfo_height() - h) // 2
        self.geometry(f"+{max(0, x)}+{max(self.d(30), y)}")
        self.deiconify()
        self.grab_set()
        self.entry.focus_set()

    def _label(self, parent, name):
        self.t.label(parent, name, 13, MUTED).pack(fill="x", pady=(self.d(10), self.d(4)))

    def _slider(self, parent, label, value, low, high, unit=""):
        t, d = self.t, self.d
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(d(10), 0))
        var = tk.IntVar(self, value)
        t.label(row, label, 13, MUTED).pack(side="left")
        t.label(row, unit, 13, BLUE).pack(side="right")
        t.label(row, color=BLUE, textvariable=var).pack(side="right")
        tk.Scale(parent, orient="horizontal", variable=var, from_=low, to=high, showvalue=False,
                 resolution=1, takefocus=True, bd=0, sliderlength=d(20), width=d(14), relief="flat",
                 bg=BLUE, activebackground=PINK, troughcolor=FIELD, highlightthickness=1,
                 highlightcolor=PINK, highlightbackground=CARD).pack(fill="x", pady=(d(5), 0))
        return var

    def _layout(self):
        t, d, voice = self.t, self.d, self.live.voice
        style = ttk.Style(self)
        style.configure("SkyUseVoice.TCombobox", padding=d(6), arrowsize=d(15), bordercolor=LINE,
                        lightcolor=FIELD, darkcolor=FIELD, background=FIELD, arrowcolor=TEXT)
        style.map("SkyUseVoice.TCombobox", fieldbackground=[("readonly", FIELD)],
                  foreground=[("readonly", TEXT)], selectbackground=[("readonly", SELECT)],
                  selectforeground=[("readonly", TEXT)], bordercolor=[("focus", PINK)])
        outer = tk.Frame(self, bg=BASE, padx=d(22), pady=d(18))
        outer.pack(fill="both", expand=True)
        t.label(outer, tr("Sprache in Live", "Voice in Live"), 21, bold=True).pack(fill="x")
        t.label(outer, tr("Sag Aktivierungswort und Auftrag zusammen oder warte auf die Antwort. "
                          "Hier bleibt das Mikrofon aus.",
                          "Say the wake phrase and request together or wait for the reply. "
                          "The microphone stays off here."), 13, MUTED, wraplength=d(670)).pack(
                              fill="x", pady=(d(5), d(14)))
        panels = tk.Frame(outer, bg=BASE)
        panels.pack(fill="both", expand=True)
        listen, speak = [tk.Frame(panels, bg=CARD, padx=d(16), pady=d(14)) for _ in range(2)]
        for i, panel in enumerate((listen, speak)):
            panels.columnconfigure(i, minsize=d(345), weight=1, uniform="voice")
            panel.grid(row=0, column=i, padx=(d(6) if i else 0, 0 if i else d(6)), sticky="nsew")
        panels.rowconfigure(0, weight=1)

        t.label(listen, tr("Zuhören", "Listening"), 16, bold=True).pack(fill="x")
        self._label(listen, tr("Aktivierungswort", "Wake phrase"))
        self.word = tk.StringVar(self, voice.word)
        self.entry = t.entry(listen, self.word, width=1, exportselection=False)
        self.entry.pack(fill="x", ipady=d(6))
        self._label(listen, tr("Erkennungssprache", "Recognition language"))
        choices = {code: _LANGS[code] for code in live_voice.LANGS}
        self.hear = _Choice(listen, t, {"auto": tr("Automatisch", "Automatic"), **choices}, voice.hear)
        t.label(listen, _hint(self.s.stt.get()), 12, BLUE, wraplength=d(300)).pack(fill="x", pady=(d(6), 0))
        self._label(listen, tr("Mikrofon für diese Sitzung", "Microphone for this session"))
        self.devices = {}
        selected = ((self.live.device, self.live.device_key) if self.live.device is not None else None)
        self.device = _Choice(listen, t, self._inputs({}, selected), selected)
        self.wait = self._slider(listen, tr("Wartezeit nach der Antwort", "Wait after reply"), voice.wait, 3, 30, " s")
        t.label(listen, tr("Beginne deinen Auftrag innerhalb dieser Zeit. „Stopp“ oder Esc beendet Live.",
                           "Start your request within this time. Say “Stop” or press Esc to end Live."),
                12, MUTED, wraplength=d(300)).pack(fill="x", pady=(d(8), 0))

        t.label(speak, tr("Sprechen", "Speaking"), 16, bold=True).pack(fill="x")
        self._label(speak, tr("Antwort auf das Aktivierungswort", "Reply to the wake phrase"))
        self.answer = tk.StringVar(self, voice.answer)
        t.entry(speak, self.answer, width=1, exportselection=False).pack(fill="x", ipady=d(6))
        self.default = t.label(speak, size=12, color=BLUE, wraplength=d(300))
        self.default.pack(fill="x", pady=(d(4), 0))
        self._label(speak, tr("Sprachausgabe", "Spoken feedback"))
        self.mode = _Choice(speak, t, {"off": tr("Aus", "Off"), "ack": tr("Nur die Antwort", "Reply only"),
                                       "replies": tr("Antwort und Ergebnisse", "Reply and results")}, voice.mode)
        self._label(speak, tr("Ausgabesprache", "Output language"))
        self.output = _Choice(speak, t, {"auto": tr("Wie Studio", "Match Studio"), **choices}, voice.language)
        self.output.box.bind("<<ComboboxSelected>>", self._default)
        self._default()
        self._label(speak, tr("Lokale Stimme", "Local voice"))
        self.name = _Choice(speak, t, self._names({}, voice.name), voice.name)
        self.rate = self._slider(speak, tr("Tempo", "Speed"), voice.rate, -6, 6)
        self.volume = self._slider(speak, tr("Lautstärke", "Volume"), voice.volume, 1, 100, " %")

        self.status = t.label(outer, color=MUTED, height=2, wraplength=d(670))
        self.status.pack(fill="x", pady=d(9))
        row = tk.Frame(outer, bg=BASE)
        row.pack(fill="x")
        self.preview = Button(row, t, tr("Vorhören", "Preview"), lambda: self.start(preview=True), icon="start")
        self.refresh = Button(row, t, tr("Neu suchen", "Refresh"), self.start, kind="link")
        if self._ready():
            self.preview.pack(side="left")
            self.refresh.pack(side="left", padx=d(6))
        else:
            Button(row, t, tr("Speichern und einrichten", "Save and set up"), self.setup_speech,
                   icon="mic").pack(side="left")
        Button(row, t, tr("Speichern", "Save"), self.save, kind="primary", icon="check").pack(side="right")
        Button(row, t, tr("Abbrechen", "Cancel"), self.close).pack(side="right", padx=d(8))

    @staticmethod
    def _inputs(devices, selected):
        options = {None: tr("Systemstandard", "System default")}
        options.update({identity: f"{identity[0]} · {label}" for identity, label in devices.items()})
        if selected not in options:
            options[selected] = tr("Eingang {n} · nicht gefunden", "Input {n} · not found").format(n=selected[0])
        return options

    @staticmethod
    def _names(names, selected):
        options = {"": tr("Passend zur Sprache", "Match language"), **names}
        if selected not in options:
            options[selected] = tr("Nicht gefunden · {name}", "Not found · {name}").format(name=selected)
        return options

    def _default(self, *_):
        code = self.output.get()
        text = live_voice.SAY_YES[language() if code == "auto" else code]
        self.default.configure(text=tr("Leer lassen für „{}“", "Leave blank for “{}”").format(text))

    def _read(self):
        word, answer = self.word.get().strip(), self.answer.get().strip()
        if not live_voice.valid_word(word):
            self.status.configure(fg=WARN, text=tr(
                "Wähle ein bis fünf Wörter mit mindestens zwei Buchstaben und höchstens 40 Zeichen. „Stopp“ ist reserviert.",
                "Use one to five words with at least two letters and up to 40 characters. “Stop” is reserved."))
            self.entry.focus_set()
            return None
        try:
            return live_voice.Voice(word=word, answer=answer, hear=self.hear.get(), language=self.output.get(),
                                    name=self.name.get(), rate=self.rate.get(), volume=self.volume.get(),
                                    wait=self.wait.get(), mode=self.mode.get())
        except (ValueError, tk.TclError):
            self.status.configure(fg=WARN, text=tr("Prüfe die Auswahl. Die Antwort darf bis zu 100 Zeichen "
                                                   "Klartext in einer Zeile enthalten.",
                                                   "Check the settings. Use up to 100 plain text characters "
                                                   "on one line for the reply."))
            return None

    def _active(self):
        return not self.closed and self.live.voice_dialog is self and not self.s.job and not self.s.closing

    def _ready(self):
        return (self.s.companion.get("enabled") is True
                and self.s.companion.get("local_stt") is True)

    def setup_speech(self):
        if self._active() and not self._ready():
            self.save()
            if self.closed:
                self.s.install(local=True)

    def start(self, *, preview=False):
        if self.job or not self._active():
            return
        if not self._ready():
            self.preview.set_enabled(False)
            self.refresh.set_enabled(False)
            self.status.configure(fg=MUTED, text=tr(
                "Du kannst jetzt speichern. Richte die lokale Spracherkennung ein, um ein Mikrofon auszuwählen "
                "oder die Antwort vorzuhören.",
                "You can save now. Set up local speech recognition to choose a microphone or preview the reply."))
            return
        args = ["voice", "--list"]
        if preview:
            voice = self._read()
            if not voice:
                return
            if voice.mode == "off":
                self.status.configure(fg=WARN, text=tr("Aktiviere die Sprachausgabe zum Vorhören.",
                                                       "Turn on spoken feedback to preview the reply."))
                return
            args = ["voice", "--preview", "--lang", language(), *voice.args()]
        self.playing = preview
        self.buffer = ""
        try:
            # Studio's runner owns a private command and reads both pipes off the Tk thread.
            self.job = self.s.runner(args)
        except (OSError, ValueError, RuntimeError):
            self._finish(None)
            return
        self.deadline = monotonic() + (32 if preview else 12)
        self.preview.set_enabled(False)
        self.refresh.set_enabled(False)
        self.status.configure(fg=BLUE, text=tr("Antwort wird vorgelesen …", "Playing the reply…") if preview
                              else tr("Suche lokale Stimmen und Mikrofone …", "Finding local voices and microphones…"))
        self.timer = self.after(40, self.poll)

    def poll(self):
        self.timer = None
        if not self.job or self.closed:
            return
        if not self._active():
            self.close()
            return
        for _ in range(32):
            try:
                kind, chunk = self.job.events.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                try:
                    data = json.loads(self.buffer) if chunk == 0 else None
                except (ValueError, RecursionError):
                    data = None
                self._finish(data if isinstance(data, dict) else None)
                return
            if kind == "out":
                self.buffer += chunk
                if len(self.buffer) > 1_048_576:
                    break
        if len(self.buffer) > 1_048_576 or monotonic() >= self.deadline:
            self.job.stop()
            self._finish(None)
            return
        self.timer = self.after(40, self.poll)

    def _finish(self, data):
        self.job = None
        self.buffer = ""
        self.preview.set_enabled(True)
        self.refresh.set_enabled(True)
        if self.playing:
            if data and data.get("ok") is True:
                self.status.configure(fg=GREEN, text=tr("Antwort abgespielt.", "Reply played."))
            else:
                self.status.configure(fg=WARN, text=tr("Wähle eine installierte Stimme oder füge im System "
                                                       "eine Stimme für die Sprache hinzu.",
                                                       "Choose an installed voice or add one for this language "
                                                       "in system settings."))
            return
        try:
            names, inputs = _catalog(data)
        except ValueError:
            self.devices = {}
            self.status.configure(fg=WARN, text=tr("Geräteliste nicht verfügbar. Du kannst speichern und später neu suchen.",
                                                   "Device list unavailable. You can save now and refresh later."))
            return
        # A replacement at the same index remains a separate choice.
        name, device = self.name.get(), self.device.get()
        self.devices = inputs
        self.name.replace(self._names(names, name), name)
        self.device.replace(self._inputs(inputs, device), device)
        if not names or not inputs or (name and name not in names) or (device is not None and device not in inputs):
            self.status.configure(fg=WARN, text=tr("Prüfe Stimmen und Mikrofone in den Systemeinstellungen "
                                                   "und wähle „Neu suchen“.",
                                                   "Check voices and microphones in system settings, then choose Refresh."))
        else:
            self.status.configure(fg=MUTED, text=tr("„Vorhören“ spielt die Antwort lokal ab.",
                                                    "Preview plays the reply on this device."))

    def save(self, *_):
        if self._active() and (voice := self._read()):
            try:
                selected = self.device.get()
                if selected is not None and selected not in self.devices:
                    self.status.configure(fg=WARN, text=tr(
                        "Dieses Mikrofon ist nicht mehr verfügbar. Wähle das Gerät erneut oder den Systemstandard.",
                        "This microphone is no longer available. Select it again or choose System default."))
                    self.device.box.focus_set()
                    return "break"
                live_voice.save(voice)
            except (OSError, KeyError, ValueError, RuntimeError):
                self.status.configure(fg=WARN, text=tr("Speichern fehlgeschlagen. Prüfe den Zugriff auf den SkyUse-Ordner.",
                                                       "Could not save. Check access to the SkyUse folder."))
                return "break"
            self.live.voice = voice
            self.live.device, self.live.device_key = selected or (None, "")
            self.live.device_name = self.devices.get(selected, "")
            self.close()
            self.live.voice_changed()
        return "break"

    def _destroyed(self, event):
        if event.widget is self:
            self._cleanup()

    def _cleanup(self):
        if self.closed:
            return
        self.closed = True
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        if self.job:
            self.job.stop()
            self.job = None
        if getattr(self.live, "voice_dialog", None) is self:
            self.live.voice_dialog = None

    def close(self, *_):
        if not self.closed:
            self._cleanup()
            self.destroy()
        return "break"
