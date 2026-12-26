"""Remember a checked loopback planner. Never load a provider profile or a grant."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from . import live_voice
from .protected_planner import CHAT, Checked, require
from .studio_commands import MODEL
from .studio_launcher import _check_path
from .studio_local_endpoint import Target
from .voice_words import _inspect, _regular, _unchanged

_ERROR = "invalid_studio_planner"
_LIMIT = 1024
_FAILURES = (OSError, ValueError, RuntimeError, TypeError, KeyError, OverflowError)


def path() -> Path:
    return live_voice.settings_path().with_name("studio-planner.json")


def _record(target, *, active=True):
    if type(target) is Checked:
        # A listener restart invalidates this generation. Do not silently mint
        # a new binding or downgrade to anonymous access on a different relay.
        if active:
            require(target)
        return {"protected": target.binding}
    if type(target) is not Target or not target.model or not MODEL.fullmatch(target.provider):
        raise ValueError(_ERROR)
    return {"server": target.server, "url": target.url, "model": target.model}


def state() -> tuple[Target | None, str | None, bool]:
    """Return the remembered target and optional direct check. Never acquire credentials."""
    try:
        file = path()
        original = _inspect(file)
        if original is None:
            return None, None, False
        if original.st_size > _LIMIT:
            raise ValueError
        flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_BINARY", 0))
        with os.fdopen(os.open(file, flags), "rb") as stream:
            _unchanged(original, _regular(os.fstat(stream.fileno())))
            raw = stream.read(_LIMIT + 1)
        _unchanged(original, _inspect(file))
        if len(raw) != original.st_size:
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=live_voice._unique)
        if not isinstance(data, dict) or not all(type(v) is str for v in data.values()):
            raise ValueError
        direct = data.pop("direct", None)
        recheck = data.pop("recheck", None)
        if direct not in (None, "local", "skyuse") or recheck not in (None, "required"):
            raise ValueError
        if not data and direct and not recheck:
            return None, direct, False
        if set(data) == {"protected"}:
            return Checked(CHAT.server, CHAT.url, CHAT.model, data["protected"]), direct, bool(recheck)
        if set(data) != {"server", "url", "model"}:
            raise ValueError
        target = Target(**data)
        _record(target)
        return target, direct, bool(recheck)
    except _FAILURES:
        pass
    raise ValueError(_ERROR)


def selection() -> tuple[Target | None, str | None]:
    return state()[:2]


def load() -> Target | None:
    """An inactive planner must never be attached to a direct command."""
    target, direct, recheck = state()
    return None if direct or recheck else target


def _store(file: Path, target: Target | None, direct: str | None, recheck: bool) -> None:
    if direct not in (None, "local", "skyuse") or type(recheck) is not bool or recheck and target is None:
        raise ValueError(_ERROR)
    original = _inspect(file)
    if target is None and direct != "skyuse":
        if original is not None:
            _unchanged(original, _inspect(file))
            file.unlink()
        return
    record = _record(target, active=not direct and not recheck) if target is not None else {}
    if direct:
        record["direct"] = direct
    if recheck:
        record["recheck"] = "required"
    raw = json.dumps(record, separators=(",", ":")).encode("utf-8")
    if len(raw) > _LIMIT:
        raise ValueError(_ERROR)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_path(file)
    temp = identity = None
    try:
        with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".studio-planner-", delete=False) as out:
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
            if current is not None and os.path.samestat(identity, current):
                temp.unlink(missing_ok=True)


def save(target: Target | None, *, direct: str | None = None, recheck=False) -> None:
    """A direct mode deactivates the saved target. Only an explicit reset forgets it."""
    try:
        return _store(path(), target, direct, recheck)
    except _FAILURES:
        pass
    raise ValueError(_ERROR)
