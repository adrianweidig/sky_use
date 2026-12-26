"""One local, explicitly enrolled wake pattern. No waveform or plaintext phrase."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import unicodedata

from . import live_voice
from .studio_launcher import _check_path
from .voice_words import _unchanged
from .wake_pattern import QUICK_REPETITIONS, REPETITIONS

_ERROR = "invalid_wake_profile"
_FAILURES = (OSError, ValueError, RuntimeError, TypeError, KeyError, OverflowError)
_LIMIT = 128 * 1024
Samples = tuple[tuple[tuple[int, ...], ...], ...]


def _file(root):
    folder = live_voice.settings_path().parent if root is None else Path(root)
    return folder / "wake-pattern.json"


def _digest(word):
    if type(word) is not str:
        raise ValueError(_ERROR)
    word = unicodedata.normalize("NFC", word)
    if not live_voice.valid_word(word):
        raise ValueError(_ERROR)
    return hashlib.sha256(word.casefold().encode("utf-8")).hexdigest()


def _sequence(values, minimum, maximum):
    if type(values) not in (list, tuple) or not minimum <= len(values) <= maximum:
        raise ValueError(_ERROR)
    return tuple(values)


def _samples(values) -> Samples:
    result = []
    values = _sequence(values, QUICK_REPETITIONS, REPETITIONS)
    if len(values) not in (QUICK_REPETITIONS, REPETITIONS):
        raise ValueError(_ERROR)
    for sample in values:
        frames = []
        for frame in _sequence(sample, 8, 128):
            row = _sequence(frame, 16, 16)
            if any(type(n) is not int or not -127 <= n <= 127 for n in row):
                raise ValueError(_ERROR)
            frames.append(row)
        result.append(tuple(frames))
    return tuple(result)


def _fields(items):
    obj = dict(items)
    if len(items) != 2 or set(obj) != {"digest", "samples"}:
        raise ValueError(_ERROR)
    return obj


def _regular(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _LIMIT
            or getattr(info, "st_file_attributes", 0) & 0x400
            or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077))):
        raise ValueError(_ERROR)
    return info


def _inspect(file):
    _check_path(file)
    try:
        return _regular(file.lstat())
    except FileNotFoundError:
        return None


def _read(file):
    before = _inspect(file)
    if before is None:
        return None, None
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    with os.fdopen(os.open(file, flags), "rb") as stream:
        _unchanged(before, _regular(os.fstat(stream.fileno())))
        raw = stream.read(_LIMIT + 1)
    _unchanged(before, _inspect(file))
    if len(raw) != before.st_size:
        raise ValueError(_ERROR)
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_fields)
    if type(obj) is not dict or not re.fullmatch("[0-9a-f]{64}", obj["digest"]):
        raise ValueError(_ERROR)
    return (obj["digest"], _samples(obj["samples"])), before


def _write(file, profile):
    previous, original = _read(file)
    if previous == profile:
        return
    if profile is None:
        _unchanged(original, _inspect(file))
        file.unlink()
        return
    raw = json.dumps(dict(digest=profile[0], samples=profile[1]), separators=(",", ":")).encode("utf-8")
    if len(raw) > _LIMIT:
        raise ValueError(_ERROR)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_path(file)
    temporary = identity = None
    try:
        with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".wake-pattern-", suffix=".tmp",
                                         delete=False) as out:
            temporary = Path(out.name)
            identity = _regular(os.fstat(out.fileno()))
            _check_path(temporary)
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        staged = _inspect(temporary)
        if staged is None or staged.st_size != len(raw) or not os.path.samestat(identity, staged):
            raise ValueError(_ERROR)
        _unchanged(original, _inspect(file))
        os.replace(temporary, file)
        temporary = None
    finally:
        if temporary is not None and identity is not None:
            staged = _inspect(temporary)
            if staged is not None and os.path.samestat(identity, staged):
                temporary.unlink(missing_ok=True)


def save(word, samples, *, root=None) -> None:
    """Replace the single profile only after a complete bank has been validated."""
    try:
        profile = _digest(word), _samples(samples)
        return _write(_file(root), profile)
    except _FAILURES:
        pass
    # Filesystem and JSON exceptions may contain a private path or the input.
    raise ValueError(_ERROR)


def load(word, *, root=None) -> Samples | None:
    try:
        digest = _digest(word)
        profile, _ = _read(_file(root))
        return profile[1] if profile is not None and profile[0] == digest else None
    except _FAILURES:
        pass
    raise ValueError(_ERROR)


def has(word, *, root=None) -> bool:
    try:
        return load(word, root=root) is not None
    except ValueError:
        return False


def exists(*, root=None) -> bool:
    try:
        return _read(_file(root))[0] is not None
    except _FAILURES:
        return False


def forget(*, root=None) -> None:
    try:
        return _write(_file(root), None)
    except _FAILURES:
        pass
    raise ValueError(_ERROR)
