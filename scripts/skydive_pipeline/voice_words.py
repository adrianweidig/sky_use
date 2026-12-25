"""Private spelling preferences. Studio can edit these without loading the speech runtime."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
import unicodedata

from . import live_voice
from .studio_launcher import _check_path

_ERROR = "invalid_voice_words"
_LIMIT = 16 * 1024
_FAILURES = (OSError, ValueError, RuntimeError, TypeError, KeyError)


def path() -> Path:
    try:
        return live_voice.settings_path().with_name("voice-words.json")
    except _FAILURES:
        pass
    raise ValueError(_ERROR)


def validate(values) -> tuple[str, ...]:
    """Same limits as the local recognizer. The first spelling of a term wins."""
    if type(values) not in (list, tuple) or len(values) > 64:
        raise ValueError(_ERROR)
    words = {}
    length = 0
    for item in values:
        if type(item) is not str or not 1 <= len(item) <= 64 or not item.isprintable():
            raise ValueError(_ERROR)
        word = unicodedata.normalize("NFC", " ".join(item.split()))
        length += max(len(item), len(word))
        if length > 1024 or not live_voice.safe_line(word, 64) or not any(c.isalnum() for c in word):
            raise ValueError(_ERROR)
        words.setdefault(word.casefold(), word)
    return tuple(words.values())


def _regular(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _LIMIT
            or getattr(info, "st_file_attributes", 0) & 0x400
            or (hasattr(os, "getuid") and info.st_uid != os.getuid())):
        raise ValueError(_ERROR)
    return info


def _inspect(file):
    _check_path(file)
    try:
        return _regular(file.lstat())
    except FileNotFoundError:
        return None


def _unchanged(before, now):
    if before is None and now is None:
        return
    if (before is None or now is None or not os.path.samestat(before, now)
            or before.st_size != now.st_size or before.st_mtime_ns != now.st_mtime_ns):
        raise ValueError(_ERROR)


def _load(file):
    before = _inspect(file)
    if before is None:
        return (), None
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    with os.fdopen(os.open(file, flags), "rb") as stream:
        _unchanged(before, _regular(os.fstat(stream.fileno())))
        raw = stream.read(_LIMIT + 1)
    _unchanged(before, _inspect(file))
    if len(raw) != before.st_size:
        raise ValueError(_ERROR)
    return validate(json.loads(raw.decode("utf-8"))), before


def read() -> tuple[str, ...]:
    try:
        return _load(path())[0]
    except _FAILURES:
        # A JSON or filesystem error can carry the full input or a private path.
        pass
    raise ValueError(_ERROR)


def _store(file, words):
    previous, original = _load(file)
    if not words:
        if original is not None:
            _unchanged(original, _inspect(file))
            file.unlink()
        return
    if words == previous:
        return
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_path(file)
    data = json.dumps(words, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".voice-words-", delete=False) as stream:
            temp = Path(stream.name)
            identity = os.fstat(stream.fileno())
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        staged = _inspect(temp)
        if staged is None or staged.st_size != len(data) or not os.path.samestat(identity, staged):
            raise ValueError(_ERROR)
        _unchanged(original, _inspect(file))
        os.replace(temp, file)
        temp = None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def save(values) -> tuple[str, ...]:
    words = validate(values)
    try:
        _store(path(), words)
        return words
    except _FAILURES:
        pass
    raise ValueError(_ERROR)
