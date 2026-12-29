"""Voice preferences are cosmetic. Opening any device or granting access is session-only."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata

from .studio_launcher import _check_path, _exists
from .spoken_languages import EXTRA_REPLIES
from .voice_matching import one_edit

SAY_YES = {"de": "Ja, ich höre.", "en": "I'm listening.", "es": "Te escucho.",
           "fr": "Je vous écoute.", "pt": "Estou ouvindo.", "zh": "我在听。",
           "it": "Ti ascolto.", "nl": "Ik luister.", "pl": "Słucham."}
# Recognition uses these codes only as optional hints. A reply language
# never implies that a recognizer or a matching system voice is installed.
LANGS = tuple(SAY_YES)
# Extra languages affect speech output only. Keep the recognizer hint list independent.
SAY_YES.update({code: items["wake"] for code, items in EXTRA_REPLIES.items()})
REPLY_LANGS = tuple(SAY_YES)
# No speech, wake phrase or recognizer output can grant capabilities.
# Some recognizers separate punctuation with spaces or split a correction
# into short sentences. Only entire stop utterances qualify, never a word
# embedded in a command, a dictation or a negative instruction.
STOP = re.compile(r"(?:(?:(?:nein|warte|bitte|wait|no|please|stop|stopp)[\s,.:!?，。：！？]+)?"
                  r"(?:stop|stopp|stoppe|stoppen|stoppt)|cancel|abbrechen|arrête|arrêter|annuler|parar|pare|detener|cancelar|"
                  r"dừng(?: lại)?|停止|取消|ferma|fermati|annulla|interrompi|annuleren|zatrzymaj|anuluj)"
                  r"[\s,.!?，。！？]*", re.I)
_NEWLY_RESERVED = re.compile(r"(?:interrompi|stoppen?|stoppt|(?:nein|warte|bitte|wait|no|please|stop|stopp)"
                             r" +(?:stop|stopp|stoppe|stoppen|stoppt))",re.I)


def safe_line(value, limit, *, empty=False):
    return (type(value) is str and (bool(value.strip()) or empty) and value == value.strip()
            and len(value) <= limit and value.isprintable() and not any(s in value for s in ("<", ">", "[[", "]]")))


def valid_word(value):
    return (safe_line(value, 40) and not STOP.fullmatch(value) and 2 <= sum(c.isalpha() for c in value)
            and all(c.isalnum() or c in " '-’" for c in value) and len(value.split()) <= 5
            and value[0].isalnum() and value[-1].isalnum())


def valid_alternate(word, alternate):
    """At most one explicitly chosen, close spelling of a single wake name."""
    if alternate == "":
        return True
    return (valid_word(word) and valid_word(alternate) and min(len(word), len(alternate)) >= 5
            and word.isalpha() and alternate.isalpha() and one_edit(word.casefold(), alternate.casefold()))


def alternate_candidate(word, text):
    """For the optional test only. Never return an utterance, address or command."""
    if type(text) is not str or len(text) > 48:
        return ""
    name = unicodedata.normalize("NFC", text.strip()).rstrip(".,!?:。！？：，")
    return name if name and valid_alternate(word, name) else ""


@dataclass(frozen=True)
class Voice:
    word: str = "SkyUse"
    answer: str = ""
    hear: str = "auto"
    language: str = "auto"
    name: str = ""
    rate: int = 0
    volume: int = 85
    wait: int = 12
    mode: str = "replies"
    alternate: str = ""

    def __post_init__(self):
        if not (valid_word(self.word) and safe_line(self.answer, 100, empty=True)
                and valid_alternate(self.word, self.alternate)
                and safe_line(self.name, 140, empty=True) and self.hear in ("auto", *LANGS)
                and self.language in ("auto", *REPLY_LANGS)
                and type(self.rate) is int and -6 <= self.rate <= 6
                and type(self.volume) is int and 1 <= self.volume <= 100
                and type(self.wait) is int and 3 <= self.wait <= 30
                and self.mode in ("off", "ack", "replies")):
            raise ValueError("invalid_voice_settings")

    def lang(self, ui):
        return self.language if self.language != "auto" else ui if ui in LANGS else "en"

    def acknowledgment(self, ui):
        return self.answer or SAY_YES[self.lang(ui)]

    def args(self):
        return ["--wake-word", self.word, *(["--wake-alternate", self.alternate] if self.alternate else []),
                "--acknowledgement=" + self.answer, "--speech-language", self.hear,
                "--voice-language", self.language, "--voice-name=" + self.name, "--voice-rate", str(self.rate),
                "--voice-volume", str(self.volume), "--command-seconds", str(self.wait), "--speak", self.mode]

    @classmethod
    def from_options(cls, opts):
        return cls(getattr(opts, "wake_word", "SkyUse"), getattr(opts, "acknowledgement", ""),
                   getattr(opts, "speech_language", "auto"), getattr(opts, "voice_language", "auto"),
                   getattr(opts, "voice_name", ""), getattr(opts, "voice_rate", 0), getattr(opts, "voice_volume", 85),
                   getattr(opts, "command_seconds", 12), getattr(opts, "speak", "off"),
                   getattr(opts, "wake_alternate", ""))


def settings_path():
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    path = base / "SkyUse" / "live-voice.json"
    _check_path(path)
    return path


def _unique(items):
    settings = dict(items)
    if len(settings) != len(items):
        raise ValueError("invalid_voice_settings")
    return settings


def load():
    try:
        path = settings_path()
        if not _exists(path):
            return Voice()
        original = path.lstat()
        with path.open("rb") as f:
            if not os.path.samestat(original, os.fstat(f.fileno())):
                return Voice()
            data = f.read(2049)
        if len(data) <= 2048:
            obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
            if isinstance(obj, dict):
                obj.setdefault("alternate", "")
            if isinstance(obj, dict) and set(obj) == {field.name for field in fields(Voice)}:
                # Previous versions allowed some of today's stop phrases as
                # wake names. Preserve output language, device-independent
                # voice preferences and mute when replacing a reserved name.
                if isinstance(obj["word"], str) and _NEWLY_RESERVED.fullmatch(obj["word"]):
                    obj["word"] = Voice.word
                    obj["alternate"] = ""
                if isinstance(obj["alternate"], str) and _NEWLY_RESERVED.fullmatch(obj["alternate"]):
                    obj["alternate"] = ""
                return Voice(**obj)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, RecursionError):
        pass
    return Voice()


def save(voice):
    if type(voice) is not Voice:
        raise ValueError("invalid_voice_settings")
    path = settings_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_path(path)
    if _exists(path) and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("invalid_voice_settings")
    raw = json.dumps(asdict(voice), ensure_ascii=False).encode("utf-8")
    if len(raw) > 2048:
        raise ValueError("invalid_voice_settings")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".live-voice-", suffix=".tmp",
                                         delete=False) as out:
            temporary = Path(out.name)
            out.write(raw)
        _check_path(path)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def decode_heard(value, word, *, armed=False, alternate=""):
    """Return stop, wake, task or ignore. A wake word must be the first whole phrase."""
    if type(value) is not str or len(value) > 1024 or not value.isprintable():
        return "ignore", ""
    value = unicodedata.normalize("NFC", value.strip())
    if not value:
        return "ignore", ""
    if alternate and valid_alternate(word, alternate):
        alt = re.match(rf"{re.escape(alternate)}(?:$|[\s,.!?:。，！？：]+)", value, re.I)
        if alt:
            tail = value[alt.end():].strip()
            if STOP.fullmatch(tail):
                return "stop", ""
            # The spelling never prefixes a command, even during a second turn.
            return ("ignore", "") if tail else ("wake", "")
    pattern = r"sky\s?use" if word.casefold() == "skyuse" else r"\s+".join(
        re.escape(part) for part in unicodedata.normalize("NFC", word).split())
    match = re.match(rf"(?:{pattern})(?:$|[\s,.!?:。，！？：]+)", value, re.I)
    rest = value[match.end():].strip() if match else value
    if STOP.fullmatch(rest) or STOP.fullmatch(re.sub(r"^sky ?use[ ,:，：]+", "", value, flags=re.I)):
        return "stop", ""
    if match and not rest:
        return "wake", ""
    if match:
        # A recognizer can merge several wake attempts into one sentence.
        # Repetition alone never becomes a planner task or a command prefix.
        again = re.compile(rf"(?:{pattern})(?:$|[\s,.!?:。，！？：]+)", re.I)
        if again.match(rest):
            while rest and (other := again.match(rest)):
                rest = rest[other.end():].strip()
            if STOP.fullmatch(rest):
                return "stop", ""
            return ("ignore", "") if rest else ("wake", "")
        if alternate and valid_alternate(word, alternate) and re.match(
                rf"{re.escape(alternate)}(?:$|[\s,.!?:。，！？：]+)", rest, re.I):
            return "ignore", ""
    if not match and not armed:
        return "ignore", ""
    return ("task", rest) if rest else ("ignore", "")


def add_arguments(p, *, preview=False):
    p.add_argument("--wake-word", default="SkyUse", help="Local wake phrase. Say it alone or before a command.")
    p.add_argument("--wake-alternate", default="", help="Optional close spelling for a standalone wake name only.")
    p.add_argument("--acknowledgement", default="", help="Short spoken answer to the wake phrase.")
    p.add_argument("--speech-language", default="auto", choices=("auto", *LANGS), help="Hint for supported recognizers.")
    p.add_argument("--voice-language", default="auto", choices=("auto", *REPLY_LANGS))
    p.add_argument("--voice-name", default="", help="Exact installed voice description from skyuse voice --list.")
    p.add_argument("--voice-rate", type=int, default=0, help="Local rate from -6 to 6.")
    p.add_argument("--voice-volume", type=int, default=85, help="Per-voice volume from 1 to 100 when supported.")
    p.add_argument("--command-seconds", type=int, default=12, help="Time to start speaking after the response (3–30).")
    p.add_argument("--speak", choices=("off", "ack", "replies"), default="ack" if preview else "off")
    if not preview:
        p.add_argument("--mic-device", type=int, help="Input index selected for this session only.")
        p.add_argument("--mic-device-key", help="Matching input key from skyuse voice --list.")


def configure(opts):
    """Apply language hints to this short-lived Live process, never to the user's other clients."""
    from .microphone import valid_device_key

    voice = Voice.from_options(opts)
    opts.studio_heard = (os.environ.pop("SKYUSE_STUDIO_HEARD", "") == "1"
                         and opts.mic and getattr(opts, "stdio", False) is True)
    # The isolated worker has a minimal environment. A custom installation
    # must keep using its own model root in this process.
    opts.isolated_audio = bool(sys.platform == "win32" and opts.studio_heard
                               and getattr(opts, "personal_wake", False)
                               and not os.environ.get("FREEFALL_MODELS_DIR"))
    device, key = getattr(opts, "mic_device", None), getattr(opts, "mic_device_key", None)
    if device is not None or key is not None:
        if (not opts.mic or type(device) is not int or not 0 <= device <= 999999
                or not valid_device_key(key)):
            raise ValueError("invalid_microphone")
        os.environ["SKYUSE_MIC_DEVICE"] = str(device)
        os.environ["SKYUSE_MIC_DEVICE_KEY"] = key
    else:
        os.environ.pop("SKYUSE_MIC_DEVICE", None)
        os.environ.pop("SKYUSE_MIC_DEVICE_KEY", None)
    if not opts.mic:
        return
    if voice.hear != "auto":
        os.environ["FREEFALL_STT_LANGUAGE"] = voice.hear
    # decode_heard matches the wake phrase independently of spelling hints.
    # Setting an environment override here would hide the user's Freefall list.
