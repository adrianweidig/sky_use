"""Opt-in planner for a single managed local chat service. No model lifecycle calls."""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sys

from . import wsl_chat
from .studio_launcher import _exists, _check_path
from .studio_local_endpoint import Target


CHAT = Target("vllm", "http://127.0.0.1:8000/v1", "mistral-5-nano")


@dataclass(frozen=True)
class Checked(Target):
    binding: str = ""

    def __post_init__(self):
        super().__post_init__()
        if (Target(self.server, self.url, self.model) != CHAT or type(self.binding) is not str
                or not re.fullmatch("[0-9a-f]{32}", self.binding)):
            raise ValueError("Invalid local service.")


def _paths():
    if sys.platform != "win32":
        raise ValueError
    home = Path(os.environ["LOCALAPPDATA"]) / "ASUS-Qwen4"
    return home / "state.json", home / "secrets" / "engine.key"


def _file(path, limit):
    _check_path(path)
    if not _exists(path):
        raise ValueError
    info = path.lstat()
    with path.open("rb") as src:
        actual = os.fstat(src.fileno())
        if not os.path.samestat(info, actual) or actual.st_nlink != 1 or actual.st_size > limit:
            raise ValueError
        data = src.read(limit+1)
    if not data or len(data) > limit:
        raise ValueError
    return data


def _unique(items):
    mapping = dict(items)
    if len(mapping) != len(items):
        raise ValueError
    return mapping


def current():
    # Discovery looks only at metadata, never reads credentials or contacts a server.
    try:
        state, key = _paths()
        doc = json.loads(_file(state, 65536).decode("utf-8-sig"), object_pairs_hook=_unique)
        if (not isinstance(doc, dict) or doc.get("desired") != "on"
                or doc.get("selected_model") != CHAT.model):
            return None
        _check_path(key)
        if not _exists(key) or not 1 <= key.stat().st_size <= 8192:
            return None
        return wsl_chat.generation()
    except (OSError, KeyError, ValueError, TypeError, RecursionError, OverflowError):
        return None


def discover():
    return CHAT if current() else None


def checked(target, binding):
    if (type(target) is not Target or target != CHAT or type(binding) is not str
            or binding != current()):
        raise ValueError("Local service changed. Check again.")
    return Checked(CHAT.server, CHAT.url, CHAT.model, binding)


def require(target):
    if type(target) is not Checked or target != checked(CHAT, target.binding):
        raise ValueError("Local service changed. Check again.")


def credentials(target):
    require(target)
    try:
        value = _file(_paths()[1], 8192).decode("ascii").strip()
        require(target)
        if value and value.isprintable() and " " not in value:
            return value
    except (OSError, KeyError, ValueError):
        pass
    raise ValueError("Local sign-in unavailable.")


def _catalog(target):
    # Plain numeric IPv4, fixed path. http.client neither follows redirects nor uses proxies.
    conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=5)
    try:
        conn.connect()
        conn.request("GET", "/v1/models", headers={"Authorization": "Bearer " + credentials(target)})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError
        data = response.read(262145)
        if len(data) > 262144:
            raise ValueError
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
        models = doc.get("data") if isinstance(doc, dict) else None
        if not isinstance(models, list) or sum(isinstance(m, dict) and m.get("id") == CHAT.model
                                               for m in models) != 1:
            raise ValueError
        require(target)
    finally:
        conn.close()


def adapter(target, *, probe=False):
    from .protected_provider import provider
    require(target)
    return provider(target, credentials, probe=probe)


async def _exercise(client, *, vision):
    from freefall.local_model import Message, number_card
    digits = str(1000 + secrets.randbelow(9000))
    if vision:
        images = [number_card(digits)]
        question = "Read the four digits in the image. Reply only with the digits."
    else:
        images = []
        question = f"Repeat these four digits exactly. Reply only with the digits: {digits}"
    reply = ""
    async for piece in client.stream([Message("user", question)], images=images, max_tokens=64):
        reply += piece
        if len(reply) > 512:
            return False
    return reply.strip() == digits


async def probe():
    """Only invoked after an explicit selection. Never execute the generated output."""
    result = dict(text=False, vision=False, success=False)
    try:
        target = checked(CHAT, current())
        _catalog(target)
        client = adapter(target, probe=True)
        result["text"] = await _exercise(client, vision=False)
        if result["text"]:
            result["vision"] = await _exercise(client, vision=True)
        require(target)
        if result["text"] and result["vision"]:
            result.update(success=True, binding=target.binding)
    except Exception:
        pass
    return result
