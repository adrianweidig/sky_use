"""Shared Live and listening preferences. Selection never grants microphone access."""
from __future__ import annotations

from collections import Counter
import json
import queue
from time import monotonic
import tkinter as tk
from tkinter import ttk

from . import live_voice, neural_catalog, studio_voice_pack as pack
from .microphone import valid_device_key
from .studio_commands import BUNDLED_STT
from .studio_i18n import LANGUAGES, language, tr
from .spoken_languages import EXTRA_REPLIES
from .studio_theme import BASE, BLUE, CARD, FIELD, GREEN, MUTED, PINK, TEXT, WARN, Button


_LANGS = {**LANGUAGES, "nl": "Nederlands", "pl": "Polski"}
_LANGS.update({code: items["label"] for code, items in EXTRA_REPLIES.items()})


def _title(page):
    if page == "listen":
        return tr("Erweiterte Stimmeinstellungen im Lauschmodus", "Advanced voice settings for listening mode")
    return tr("Erweiterte Stimmeinstellungen für Live", "Advanced voice settings for Live")


def _initial_voice(live):
    candidate = getattr(live, "edit_voice", None)
    return candidate if isinstance(candidate, live_voice.Voice) else live.voice


def _system_mic():
    return tr("Standardmikrofon", "Default microphone")


def _hint(model):
    if model == "canary:180m-flash":
        return tr("Die Auswahl gilt für Deutsch, Englisch, Spanisch und Französisch.",
                  "This choice applies to German, English, Spanish and French.")
    if model in BUNDLED_STT:
        return tr("SkyUse erkennt deine Sprache automatisch und speichert deine Auswahl für andere Sprachmodelle.",
                  "SkyUse detects your language automatically and saves your choice for other speech models.")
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
    names = {name: pack.display_name(name) if code == "mul" else f"{name} ({_LANGS.get(code, code)})"
             for name, code in voices if counts[name] == 1 and (code == "mul" or not neural_catalog.alias(name))}
    inputs = [item for item in data["inputs"][:128] if isinstance(item, dict)
              and type(item.get("index")) is int and 0 <= item["index"] <= 999999
              and live_voice.safe_line(item.get("name"), 110) and live_voice.safe_line(item.get("host"), 36)]
    counts = Counter(item["index"] for item in inputs)
    inputs = [item for item in inputs if counts[item["index"]] == 1 and valid_device_key(item.get("key"))]
    devices = {(item["index"], item["key"]): item["name"] for item in inputs}
    # Both menus share stable numbers for duplicates. Device keys and system indices stay internal.
    counts = Counter(name.casefold() for name in devices.values())
    reserved = {_system_mic().casefold(), tr("Neu suchen", "Refresh").casefold()}
    occupied = set(counts) | reserved
    seen = Counter()
    for identity in sorted(devices):
        name = devices[identity]
        key = name.casefold()
        if counts[key] > 1 or key in reserved:
            while True:
                seen[key] += 1
                label = f"{name} ({seen[key]})"
                if label.casefold() not in occupied:
                    occupied.add(label.casefold())
                    devices[identity] = label
                    break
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


def _menu_labels(labels, measure, width):
    """Keep both ends of a long name and distinguish even identical shortened names."""
    seen = set()
    result = []
    for label in labels:
        suffix = ""
        number = 1
        while True:
            text = label
            if measure(text + suffix) > width:
                # The last words often distinguish devices with the same model name.
                lo, hi = 0, len(label)
                while lo + 1 < hi:
                    mid = (lo + hi) // 2
                    trial = label[:(mid + 1)//2] + "…" + label[len(label) - mid//2:]
                    if measure(trial + suffix) <= width:
                        lo = mid
                    else:
                        hi = mid
                text = label[:(lo + 1)//2] + "…" + label[len(label) - lo//2:]
            text += suffix
            if text.casefold() not in seen:
                break
            number += 1
            suffix = f" ({number})"
        seen.add(text.casefold())
        result.append(text)
    return tuple(result)


class _Choice:
    """A read-only menu with stable values independent of translated or truncated labels."""
    def __init__(self, parent, theme, options, value, *, detail=False):
        self.detail = None
        self.font = theme.f(13)
        if detail:
            parent = tk.Frame(parent, bg=CARD)
            parent.pack(fill="x")
            self.detail = theme.label(parent, size=11, color=MUTED, wraplength=theme.d(292))
            self.room = theme.d(246)
        self.box = ttk.Combobox(parent, style="SkyUseVoice.TCombobox", font=self.font, width=1,
                                height=8, state="readonly", exportselection=False, takefocus=True)
        self.box.pack(fill="x")
        if detail:
            self.box.bind("<<ComboboxSelected>>", self._explain)
        self.replace(options, value)

    def replace(self, options, value):
        self.keys = tuple(options)
        self.labels = tuple(options.values())
        self.shown = (_menu_labels(self.labels, self.font.measure, self.room)
                      if self.detail is not None else self.labels)
        self.box.configure(values=self.shown)
        self.box.current(self.keys.index(value))
        if self.detail is not None:
            self._explain()

    def _explain(self, *_):
        index = self.box.current()
        if 0 <= index < len(self.labels) and self.labels[index] != self.shown[index]:
            self.detail.configure(text=self.labels[index])
            self.detail.pack(fill="x")
        else:
            self.detail.pack_forget()

    def get(self):
        index = self.box.current()
        if not 0 <= index < len(self.keys):
            raise ValueError("missing selection")
        return self.keys[index]


class _Dialog(tk.Toplevel):
    meter = test_input = pack_dialog = pack_button = None
    voices = None

    def __init__(self, live):
        self.live, self.s = live, live.s
        self.t, self.d = self.s.t, self.s.d
        self.job = self.timer = None
        self.closed = False
        root = self.s.root
        super().__init__(root, bg=BASE)
        self.withdraw()
        self.transient(root)
        self.heading = _title(getattr(self.s, "page", "live"))
        self.title(self.heading + " · SkyUse")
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
        self.t.label(parent, name, 13, MUTED, wraplength=self.d(294)).pack(fill="x", pady=(self.d(7), self.d(3)))

    def _slider(self, parent, label, value, low, high, unit=""):
        t, d = self.t, self.d
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(d(7), 0))
        var = tk.IntVar(self, value)
        t.label(row, label, 13, MUTED, wraplength=d(242)).pack(side="left")
        t.label(row, unit, 13, BLUE).pack(side="right")
        t.label(row, color=BLUE, textvariable=var).pack(side="right")
        tk.Scale(parent, orient="horizontal", variable=var, from_=low, to=high, showvalue=False,
                 resolution=1, takefocus=True, bd=0, sliderlength=d(20), width=d(14), relief="flat", sliderrelief="flat",
                 bg=BLUE, activebackground=PINK, troughcolor=FIELD, highlightthickness=1,
                 highlightcolor=PINK, highlightbackground=CARD).pack(fill="x", pady=(d(3), 0))
        return var

    def _layout(self):
        t, d, voice = self.t, self.d, _initial_voice(self.live)
        t.choice_style(self, "SkyUseVoice.TCombobox", compact=True)
        outer = tk.Frame(self, bg=BASE, padx=d(16), pady=d(13))
        outer.pack(fill="both", expand=True)
        from . import studio_words
        header = tk.Frame(outer, bg=BASE)
        header.pack(fill="x")
        self.words_button = Button(header, t, studio_words.dictionary_label(),
                                   lambda: studio_words.edit(self.s, self), height=33)
        self.words_button.pack(side="right", padx=(d(8),0))
        t.label(header, self.heading, 20, bold=True, wraplength=d(458)).pack(side="left", fill="x", expand=True)
        t.label(outer, tr("Die Einstellungen gelten für Live und den Lauschmodus. Erst der Test öffnet das Mikrofon.",
                          "These settings apply to Live and listening mode. The microphone stays off until you start a test."),
                13, MUTED, wraplength=d(664)).pack(fill="x", pady=(d(4), d(10)))
        panels = tk.Frame(outer, bg=BASE)
        panels.pack(fill="both", expand=True)
        listen, speak = [tk.Frame(panels, bg=CARD, padx=d(13), pady=d(10)) for _ in range(2)]
        for i, panel in enumerate((listen, speak)):
            panels.columnconfigure(i, minsize=d(338), weight=1, uniform="voice")
            panel.grid(row=0, column=i, padx=(d(6) if i else 0, 0 if i else d(6)), sticky="nsew")
        panels.rowconfigure(0, weight=1)

        t.label(listen, tr("Mikrofon und Sprachbefehle", "Microphone and voice commands"),
                16, bold=True, wraplength=d(300)).pack(fill="x")
        self._label(listen, tr("Aktivierungswort", "Wake phrase"))
        self.word = tk.StringVar(self, voice.word)
        self.alternate = tk.StringVar(self, voice.alternate)
        self.entry = t.entry(listen, self.word, width=1, exportselection=False)
        self.entry.pack(fill="x", ipady=d(6))
        hint = t.label(listen, "", 12, MUTED, wraplength=d(300))
        hint.pack(fill="x", pady=(d(4), 0))
        def display_variant(*_):
            name = self.alternate.get()
            hint.configure(text=(
                tr("Auch „{}“ allein weckt SkyUse. Im Mikrofontest kannst du die Variante entfernen.",
                   "“{}” alone also wakes SkyUse. Remove this spelling in Test microphone.").format(name)
                if name else tr("Sag das Wort und deinen Auftrag zusammen oder warte auf die Antwort.",
                                "Say the phrase and your request together or wait for the reply.")))
        self.word.trace_add("write", lambda *_: self.alternate.set(""))
        self.alternate.trace_add("write", display_variant)
        display_variant()
        self._label(listen, tr("Sprache deiner Aufträge", "Language of your requests"))
        choices = {code: _LANGS[code] for code in live_voice.LANGS}
        self.hear = _Choice(listen, t, {"auto": tr("Automatisch", "Automatic"), **choices}, voice.hear)
        t.label(listen, _hint(self.s.stt.get()), 12, BLUE, wraplength=d(300)).pack(fill="x", pady=(d(6), 0))
        self._label(listen, tr("Mikrofon für diese Sitzung", "Microphone for this session"))
        self.devices = {}
        selected = ((self.live.device, self.live.device_key) if self.live.device is not None else None)
        self.device = _Choice(listen, t, self._inputs(None, selected, getattr(self.live, "device_name", "")),
                              selected, detail=True)
        self.wait = self._slider(listen, tr("Wartezeit nach der Antwort", "Wait after reply"), voice.wait, 3, 30, " s")
        t.label(listen, tr("So lange wartet SkyUse nach seiner Antwort, bis du zu sprechen beginnst.",
                           "This is how long SkyUse waits for you to start speaking after it replies."),
                12, MUTED, wraplength=d(300)).pack(fill="x", pady=(d(8), 0))

        t.label(speak, tr("Antwort und Stimme", "Reply and voice"),
                16, bold=True, wraplength=d(300)).pack(fill="x")
        self._label(speak, tr("Antwort auf das Aktivierungswort", "Reply to the wake phrase"))
        self.answer = tk.StringVar(self, voice.answer)
        t.entry(speak, self.answer, width=1, exportselection=False).pack(fill="x", ipady=d(6))
        self.default = t.label(speak, size=12, color=BLUE, wraplength=d(300))
        self.default.pack(fill="x", pady=(d(4), 0))
        self._label(speak, tr("Was SkyUse vorliest", "What SkyUse reads aloud"))
        self.mode = _Choice(speak, t, {"off": tr("Aus", "Off"), "ack": tr("Nur die Antwort", "Reply only"),
                                       "replies": tr("Antwort und Ergebnisse", "Reply and results")}, voice.mode)
        self._label(speak, tr("Sprache der Antwort", "Reply language"))
        replies = dict(sorted(_LANGS.items(), key=lambda entry: entry[1].casefold()))
        self.output = _Choice(speak, t, {"auto": tr("Wie Studio", "Match Studio"), **replies}, voice.language)
        self.output.box.bind("<<ComboboxSelected>>", self._default)
        self._default()
        row = tk.Frame(speak, bg=CARD)
        row.pack(fill="x", pady=(d(2), d(1)))
        t.label(row, tr("Installierte Stimme", "Installed voice"), 13, MUTED).pack(side="left")
        if self._ready():
            self.pack_button = Button(row, t, pack.label("open"), self.open_pack, kind="link", height=24)
            self.pack_button.pack(side="right")
        self.name = _Choice(speak, t, self._names(None, voice.name), voice.name, detail=True)
        for choice in (self.name, self.output):
            choice.box.bind("<<ComboboxSelected>>", self._selection_note, add="+")
        self.rate = self._slider(speak, tr("Sprechtempo", "Speaking speed"), voice.rate, -6, 6)
        self.volume = self._slider(speak, tr("Lautstärke", "Volume"), voice.volume, 1, 100, " %")

        self.status = t.label(outer, color=MUTED, height=3, wraplength=d(664))
        self.status.pack(fill="x", pady=d(4))
        row = tk.Frame(outer, bg=BASE)
        row.pack(fill="x")
        self.preview = Button(row, t, tr("Vorhören", "Preview"), lambda: self.start(preview=True), icon="start")
        self.refresh = Button(row, t, tr("Neu suchen", "Refresh"), self.start, kind="link")
        if self._ready():
            self.preview.pack(side="left")
            self.refresh.pack(side="left", padx=d(6))
            self.test_input = Button(row, t, tr("Mikrofon testen", "Test microphone"), self.open_meter,
                                     icon="mic", kind="link")
            self.test_input.pack(side="left")
        else:
            Button(row, t, tr("Speichern und einrichten", "Save and set up"), self.setup_speech,
                   icon="mic").pack(side="left")
        Button(row, t, tr("Speichern", "Save"), self.save, kind="primary", icon="check").pack(side="right")
        Button(row, t, tr("Abbrechen", "Cancel"), self.close).pack(side="right", padx=d(8))

    @staticmethod
    def _inputs(devices, selected, previous=""):
        options = {None: _system_mic(), **(devices or {})}
        if selected not in options:
            if devices is None:
                options[selected] = previous or tr("Mikrofon wird gesucht …", "Looking for the microphone…")
            elif previous:
                options[selected] = tr("Nicht verfügbar · {name}", "Unavailable · {name}").format(name=previous)
            else:
                options[selected] = tr("Bisheriges Mikrofon nicht verfügbar", "Previous microphone unavailable")
        return options

    @staticmethod
    def _names(names, selected):
        options = {"": tr("Passend zur Sprache", "Match language"), **(names or {})}
        if selected not in options:
            title = pack.display_name(selected)
            options[selected] = (title if names is None else
                                 tr("Nicht verfügbar · {name}", "Unavailable · {name}").format(name=title))
        return options

    def _default(self, *_):
        text = live_voice.Voice(language=self.output.get()).acknowledgment(language())
        self.default.configure(text=tr("Leer lassen für „{}“", "Leave blank for “{}”").format(text))

    def _voice_problem(self, name, lang):
        if neural_catalog.alias(name):
            if not neural_catalog.supported(lang):
                return pack.label("unsupported")
            if self.voices is not None and name not in self.voices:
                return tr("Nicht verfügbar · {name}", "Unavailable · {name}").format(name=pack.display_name(name))
        return ""

    def _selection_note(self, *_):
        if self.job or not self._ready():
            return
        lang = live_voice.Voice(language=self.output.get()).lang(language())
        name = self.name.get()
        problem = self._voice_problem(name, lang)
        if problem:
            self.status.configure(fg=WARN, text=problem)
        else:
            text = tr("„Vorhören“ spielt die Antwort lokal ab.", "Preview plays the reply on this device.")
            self.status.configure(fg=MUTED, text=self._with_voice(name, text))

    @staticmethod
    def _with_voice(name, text):
        return f"{pack.display_name(name)} · {text}" if neural_catalog.alias(name) else text

    def _read(self):
        word, answer = self.word.get().strip(), self.answer.get().strip()
        if not live_voice.valid_word(word):
            self.status.configure(fg=WARN, text=tr(
                "Wähle ein bis fünf Wörter mit mindestens zwei Buchstaben und höchstens 40 Zeichen. „Stopp“ ist reserviert.",
                "Use one to five words with at least two letters and up to 40 characters. “Stop” is reserved."))
            self.entry.focus_set()
            return None
        try:
            voice = live_voice.Voice(word=word, alternate=self.alternate.get(), answer=answer,
                                     hear=self.hear.get(), language=self.output.get(),
                                     name=self.name.get(), rate=self.rate.get(), volume=self.volume.get(),
                                     wait=self.wait.get(), mode=self.mode.get())
        except (ValueError, tk.TclError):
            self.status.configure(fg=WARN, text=tr("Prüfe die Auswahl. Die Antwort darf bis zu 100 Zeichen "
                                                   "Klartext in einer Zeile enthalten.",
                                                   "Check the settings. Use up to 100 plain text characters "
                                                   "on one line for the reply."))
            return None
        problem = self._voice_problem(voice.name, voice.lang(language()))
        if problem and voice.mode != "off":
            self.status.configure(fg=WARN, text=problem)
            self.name.box.focus_set()
            return None
        return voice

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

    def open_pack(self):
        if self.job or self.meter or self.pack_dialog or not self._active() or not self._ready():
            return
        installed = any(neural_catalog.alias(name) for name in self.voices or {})
        lang = live_voice.Voice(language=self.output.get()).lang(language())
        self.pack_dialog = pack.VoicePack(self, installed, neural_catalog.supported(lang))

    def open_meter(self):
        if self.job or self.meter or self.pack_dialog or not self._active() or not self._ready():
            return
        from .studio_meter import Meter
        try:
            selected = self.device.get()
            label = self.devices[selected] if selected is not None else _system_mic()
            self.meter = Meter(self, selected, label)
        except (ValueError, KeyError):
            self.status.configure(fg=WARN, text=tr(
                "Dieses Mikrofon ist nicht mehr verfügbar. Wähle ein anderes Gerät oder das Standardmikrofon.",
                "This microphone is no longer available. Choose another device or the system default microphone."))
            self.device.box.focus_set()

    def start(self, *, preview=False, installed=False):
        if self.job or self.meter or self.pack_dialog or not self._active():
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
        self._run(args, preview_name=voice.name if preview else None, installed=installed)

    def _controls(self, enabled):
        for button in (self.preview, self.refresh, self.test_input, self.pack_button):
            if button:
                button.set_enabled(enabled)

    def _run(self, args, *, preview_name=None, installed=False):
        self.preview_name = preview_name
        self.just_installed = installed
        self.buffer = ""
        try:
            # Studio's runner owns a private command and reads both pipes off the Tk thread.
            self.job = self.s.runner(args)
        except (OSError, ValueError, RuntimeError):
            self._finish(None)
            return
        self._controls(False)
        if self.pack_dialog:
            self.deadline = monotonic() + 600
        elif preview_name is not None:
            self.deadline = monotonic() + 32
            text = tr("Antwort wird vorgelesen …", "Playing the reply…")
            self.status.configure(fg=BLUE, text=self._with_voice(preview_name, text))
        else:
            self.deadline = monotonic() + 12
            self.status.configure(fg=BLUE, text=tr("Suche lokale Stimmen und Mikrofone …",
                                                   "Finding local voices and microphones…"))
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
                    if chunk == 1 and self.pack_dialog:
                        reason = json.loads(self.buffer).get("reason") if self.buffer.lstrip().startswith("{") else None
                        data = {"ok": False, "reason": reason} if reason in ("runtime", "conflict") else None
                    else:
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
        self._controls(True)
        if self.pack_dialog:
            self.pack_dialog.close()
            if data and data.get("ok") is True and data.get("reason") == "installed":
                self.start(installed=True)
            else:
                reason = data.get("reason") if data else None
                self.status.configure(fg=WARN, text=pack.label(
                    reason if reason in ("runtime", "conflict") else "failed"))
            return
        if self.preview_name is not None:
            if data and data.get("ok") is True:
                text = tr("Antwort abgespielt.", "Reply played.")
                self.status.configure(fg=GREEN, text=self._with_voice(self.preview_name, text))
            else:
                text = tr("Wähle eine installierte Stimme oder füge im System eine Stimme für die Sprache hinzu.",
                          "Choose an installed voice or add one for this language in system settings.")
                self.status.configure(fg=WARN, text=self._with_voice(self.preview_name, text))
            return
        failed = False
        try:
            names, inputs = _catalog(data)
        except ValueError:
            names, inputs, failed = {}, {}, True
        # A replacement at the same index remains a separate choice.
        name, device = self.name.get(), self.device.get()
        previous = self.devices.get(device, "")
        if device == (self.live.device, getattr(self.live, "device_key", "")):
            previous = previous or getattr(self.live, "device_name", "")
        self.devices = inputs
        self.voices = names
        self.name.replace(self._names(names, name), name)
        self.device.replace(self._inputs(inputs, device, previous), device)
        lang = live_voice.Voice(language=self.output.get()).lang(language())
        if neural_catalog.alias(name) and not neural_catalog.supported(lang):
            self.status.configure(fg=WARN, text=pack.label("unsupported"))
        elif failed or (self.just_installed and not any(neural_catalog.alias(key) for key in names)):
            self.status.configure(fg=WARN, text=tr("Geräteliste nicht verfügbar. Du kannst speichern und später neu suchen.",
                                                   "Device list unavailable. You can save now and refresh later."))
        elif self.just_installed:
            self.status.configure(fg=GREEN, text=pack.label("installed"))
            self.name.box.focus_set()
        elif not names or not inputs or (name and name not in names) or (device is not None and device not in inputs):
            self.status.configure(fg=WARN, text=tr("Prüfe Stimmen und Mikrofone in den Systemeinstellungen "
                                                   "und wähle „Neu suchen“.",
                                                   "Check voices and microphones in system settings, then choose Refresh."))
        else:
            self._selection_note()

    def save(self, *_):
        if not self.meter and not self.pack_dialog and self._active() and (voice := self._read()):
            try:
                selected = self.device.get()
                if selected is not None and selected not in self.devices:
                    self.status.configure(fg=WARN, text=tr(
                        "Dieses Mikrofon ist nicht mehr verfügbar. Wähle ein anderes Gerät oder das Standardmikrofon.",
                        "This microphone is no longer available. Choose another device or the system default microphone."))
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
            if getattr(self.s, "page", None) == "listen" and hasattr(self.s, "listener"):
                self.s.listener.accept_voice(voice)
            self.live.voice_changed()
        return "break"

    def _destroyed(self, event):
        if event.widget is self:
            self._cleanup()

    def _cancel_job(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        if self.job:
            self.job.stop()
            self.job = None
        self.buffer = ""

    def _cleanup(self):
        if self.closed:
            return
        self.closed = True
        self._cancel_job()
        if getattr(self.live, "voice_dialog", None) is self:
            self.live.voice_dialog = None

    def close(self, *_, shutdown=False):
        if self.meter:
            return self.meter.close(close_owner=True, shutdown=shutdown)
        if not self.closed:
            self._cleanup()
            self.destroy()
            if shutdown:
                self.s.close()
        return "break"
