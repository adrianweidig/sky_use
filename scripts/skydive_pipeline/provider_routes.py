"""Per-use preferences. No credentials, account names, endpoints or permissions."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from . import live_voice
from .studio_i18n import tr
from .studio_launcher import _check_path
from .voice_words import _inspect, _unchanged

PURPOSES = ("text", "image", "window")
# Names also identify existing Freefall adapters. Keep custom URLs out of this selector.
NAMES = {"gemini": "Google Gemini", "codex": "Codex (ChatGPT)", "openai": "OpenAI API",
         "anthropic": "Anthropic Claude", "openrouter": "OpenRouter", "xai": "xAI Grok",
         "deepseek": "DeepSeek"}
KEYS = {"gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "openai": ("OPENAI_API_KEY",),
        "anthropic": ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"), "openrouter": ("OPENROUTER_API_KEY",),
        "xai": ("XAI_API_KEY",), "deepseek": ("DEEPSEEK_API_KEY",)}
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,87}(?:/[a-zA-Z0-9][a-zA-Z0-9_.-]{0,87})?")


def parse(spec):
    if isinstance(spec, str):
        vendor, _, model = spec.partition(":")
        if (vendor in NAMES and _MODEL.fullmatch(model) and ".." not in model
                and (vendor == "openrouter" or "/" not in model)
                and not re.search(r"(?i)(?:^|/)(?:sk-|ghp_|aiza|bearer|xai-)", model)
                and not re.search(r"[A-Za-z0-9_]{36}", model)):
            return vendor, model
    raise ValueError(tr("Prüfe Anbieter und Modell-ID. Keine Schlüssel oder URLs eintragen.",
                        "Check provider and model ID. Do not enter keys or URLs."))


def label(spec):
    if not spec:
        return tr("Lokal", "Local")
    vendor, model = parse(spec)
    return NAMES[vendor] + "    " + model


def _file():
    return live_voice.settings_path().with_name("studio-providers.json")


def validate(values):
    if type(values) is not dict or set(values) != set(PURPOSES):
        raise ValueError("invalid_provider_selection")
    for value in values.values():
        if value != "":
            parse(value)
    return values


def load():
    f = _file()
    original = _inspect(f)
    if original is None:
        return dict.fromkeys(PURPOSES, "")
    with f.open("rb") as h:
        if not os.path.samestat(original, os.fstat(h.fileno())):
            raise ValueError("provider_selection_changed")
        data = h.read(2049)
    if len(data) > 2048:
        raise ValueError("invalid_provider_selection")
    return validate(json.loads(data))


def save(values):
    data = json.dumps(validate(values), sort_keys=True).encode("ascii")
    f = _file()
    original = _inspect(f)
    f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_path(f)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=f.parent, delete=False) as h:
            tmp = Path(h.name)
            identity = os.fstat(h.fileno())
            h.write(data)
            h.flush()
            os.fsync(h.fileno())
        staged = _inspect(tmp)
        if staged is None or not os.path.samestat(identity, staged) or staged.st_size != len(data):
            raise ValueError("provider_selection_changed")
        _unchanged(original, _inspect(f))
        os.replace(tmp, f)
        tmp = None
    finally:
        if tmp is not None:
            current = _inspect(tmp)
            if current is not None and os.path.samestat(identity, current):
                tmp.unlink(missing_ok=True)


def selected(purpose):
    try:
        return load()[purpose]
    except (ValueError, KeyError, TypeError, RecursionError, OSError):
        raise ValueError(tr("Anbieterwahl unter „Verbindung“ prüfen.", "Check providers in Connection.")) from None


def disclosure(purpose, spec):
    msg = {
        "text": tr("Nur der eingegebene Text wird übermittelt. Kein Bild und kein Mikrofonton.",
                   "Only the entered text is shared. No images or microphone audio."),
        "image": tr("Jede Bildfrage dieser Sitzung sendet den Fragetext und ein Bild der gewählten Ansicht. "
                    "Das Mikrofon wird lokal ausgewertet. Keine Steuerung. Esc beendet die Sitzung.",
                    "Each image question in this session shares its text and one picture of the selected view. "
                    "Speech is recognized locally. No control. Esc ends the session."),
        "window": tr("Der Anbieter erhält den Auftrag und kann während dieser Aufgabe mehrere Bilder "
                     "der freigegebenen Ansicht erhalten. Eingaben bleiben an die gewählte Betriebsart gebunden.",
                     "The provider receives the task and may receive multiple images of the shared view "
                     "during this task. The selected operating mode governs input."),
    }[purpose]
    return tr("Externer Anbieter", "External provider") + "    " + label(spec) + "\n" + msg + "\n" + tr(
        "Kontingent oder API-Kosten können anfallen.", "This may use quota or incur API charges.")


def window_request(studio, text):
    from . import studio_commands as spec
    if studio.engine != spec.PILOT or studio.source != spec.TEXT or studio.preview_planner:
        return ""
    choice = selected("window")
    if choice:
        from .local_commands import parse as direct
        from .desktop_commands import parse as desktop
        if desktop(text) or direct(text, studio.region):
            return ""
    return choice


def check_args(args):
    """Match the selected purpose to the final CLI before any worker is started."""
    def value(key):
        if args.count(key) != 1 or args[-1] == key:
            raise ValueError("invalid_provider_binding")
        return args[args.index(key)+1]
    if "--studio-external" in args:
        purpose = "window"
        spec = value("--provider")
        valid = (args[0] == "pilot" and args.count("--allow-hosted") == 1
                 and args.count("--studio-external") == 1 and "--image-provider" not in args)
    elif "--image-provider" in args:
        purpose = "image"
        spec = value("--image-provider")
        valid = (args[0] == "live" and args.count("--share-image-questions") == 1
                 and not set(args).intersection(("--provider","--apply","--activate","--full-access",
                                                "--ground","--watch","--prepare-direct","--allow-hosted")))
    else:
        return None
    parse(spec)
    if (not valid or value("--decider") != "local" or "--studio-local-url" in args
            or selected(purpose) != spec):
        raise ValueError(tr("Anbieterwahl geändert. Aufgabe erneut prüfen.",
                            "Provider selection changed. Review the task again."))
    return spec


def environment(spec):
    """Only the chosen provider's environment keys can enter its worker."""
    from .studio_bound_planner import local_environment
    env = local_environment()
    if spec:
        vendor, _ = parse(spec)
        for key in KEYS.get(vendor, ()):
            if os.environ.get(key):
                env[key] = os.environ[key]
    return env
