"""Persist only the user's explicit choice of a bundled speech recognizer."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from . import live_voice
from .studio_commands import BUNDLED_STT
from .studio_launcher import _check_path
from .voice_words import _inspect, _regular, _unchanged

_ERROR = "invalid_studio_recognizer"
_FAILURES = (OSError, ValueError, KeyError, TypeError, RuntimeError)
_LIMIT = 128


def path() -> Path:
    try:
        return live_voice.settings_path().with_name("studio-recognizer.json")
    except _FAILURES:
        pass
    raise ValueError(_ERROR)


def load() -> str:
    """A missing or invalid preference never selects a different recognizer."""
    try:
        file = path()
        original = _inspect(file)
        if original is None or original.st_size > _LIMIT:
            return ""
        flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_BINARY", 0))
        with os.fdopen(os.open(file, flags), "rb") as stream:
            _unchanged(original, _regular(os.fstat(stream.fileno())))
            raw = stream.read(_LIMIT + 1)
        _unchanged(original, _inspect(file))
        if len(raw) != original.st_size:
            return ""
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=live_voice._unique)
        if isinstance(data, dict) and set(data) == {"recognizer"} and data["recognizer"] in BUNDLED_STT:
            return data["recognizer"]
    except _FAILURES:
        pass
    return ""


def _store(file: Path, spec: str) -> None:
    original = _inspect(file)
    if not spec:
        if original is not None:
            _unchanged(original, _inspect(file))
            file.unlink()
        return
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_path(file)
    raw = json.dumps({"recognizer": spec}).encode("utf-8")
    temp = identity = None
    try:
        with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".studio-recognizer-", delete=False) as out:
            temp = Path(out.name)
            identity = os.fstat(out.fileno())
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        staged = _inspect(temp)
        if staged is None or staged.st_size != len(raw) or not os.path.samestat(identity, staged):
            raise ValueError(_ERROR)
        _unchanged(original, _inspect(file))
        os.replace(temp, file)
        temp = None
    finally:
        if temp is not None:
            current = _inspect(temp)
            if current is not None and (identity is None or os.path.samestat(identity, current)):
                temp.unlink(missing_ok=True)


def save(spec: str) -> None:
    """Save an exact local identifier, or remove the preference on explicit reset."""
    if type(spec) is not str or (spec and spec not in BUNDLED_STT):
        raise ValueError(_ERROR)
    try:
        return _store(path(), spec)
    except _FAILURES:
        # Neither the profile path nor exception details belong in the UI.
        pass
    raise ValueError(_ERROR)
