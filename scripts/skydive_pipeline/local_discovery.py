"""Read-only Studio setup hints. No inference, credentials, config changes or model starts."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import os
from pathlib import PureWindowsPath
import re
import socket
import subprocess
import sys
from time import monotonic

import h11

import skyuse_companion as companion
from .studio_commands import BUNDLED_STT
from .studio_local_endpoint import SERVERS, Target, default_url, model_id


@dataclass(frozen=True)
class Discovery:
    """A recommendation is a candidate for Studio's explicit test, never a test result."""
    planners: tuple[Target, ...] = field(repr=False)
    recommended: Target | None = field(repr=False)
    ambiguous: bool
    freefall: bool
    local_stt: bool
    speech_models: tuple[str, ...]
    wsl: tuple[str, ...] = field(repr=False)
    decision: dict
    decisions: tuple[Target, ...] = field(default=(), repr=False)


# vLLM, oMLX and generic compatible servers share one preset port. Ask it only once.
_PORTS = {SERVERS[k][1]: k for k in ("ollama", "lmstudio", "openai-compatible")}
_TIMEOUT = .75
_LIMIT = 1_048_576
_NON_CHOICE = re.compile(
    r"(?:^|[.:/_@-])(?:embed(?:ding)?s?|rerank(?:er)?|whisper|tts|asr|moderation|cloud)(?:$|[.:/_@-])", re.I)
_NOT_PLANNER = re.compile(
    r"(?:^|[.:/_@-])(?:embed(?:ding)?s?|rerank(?:er)?|whisper|tts|asr|moderation|decision|"
    r"clef-flash|d3-flash|cloud)(?:$|[.:/_@-])|(?:^|/)gemma3:(?:1b|270m)(?:$|-)", re.I)
# Name hints only break ties with unknown models. Explicit model metadata ranks higher.
_VISION = re.compile(r"vision|(?:^|[._/-])vl(?:m|[-.:_/]|$)|qwen2\.5vl|qwen3\.5|llava|"
                     r"moondream|minicpm-v|gemma3|ui-tars|mistral-small3", re.I)


def _unique(items):
    data = dict(items)
    if len(data) != len(items):
        raise ValueError("duplicate key")
    return data


def _listing(port: int):
    """One bounded GET. Numeric IPv4 avoids DNS, proxy settings and automatic redirects."""
    if port not in _PORTS:
        return []
    host = "127.0.0.1"
    conn = h11.Connection(h11.CLIENT, max_incomplete_event_size=16384)
    request = h11.Request(method="GET", target="/v1/models", headers=[
        ("Host", f"{host}:{port}"), ("Accept", "application/json"), ("Connection", "close"),
    ])
    body = bytearray()
    deadline, budget = monotonic() + _TIMEOUT, _LIMIT
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as peer:
        peer.settimeout(_TIMEOUT)
        peer.connect((host, port))
        peer.sendall(conn.send(request) + conn.send(h11.EndOfMessage()))
        while True:
            event = conn.next_event()
            if event is h11.NEED_DATA:
                remaining = deadline - monotonic()
                if remaining <= 0 or budget <= 0:
                    return []
                peer.settimeout(remaining)
                chunk = peer.recv(min(16384, budget))
                budget -= len(chunk)
                conn.receive_data(chunk)
            elif isinstance(event, h11.Response):
                if event.status_code != 200:
                    return []
            elif isinstance(event, h11.Data):
                body.extend(event.data)
            elif isinstance(event, h11.EndOfMessage):
                if event.headers or conn.trailing_data[0]:
                    return []
                break
            else:
                return []
    data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(data, dict) or "error" in data or not isinstance(data.get("data"), list):
        return []
    return data["data"][:500]


def _rank(row, model):
    """Ignore known nonplanners and explicit text-only or remote models."""
    if _NOT_PLANNER.search(model) or row.get("remote_host") or row.get("remote_model"):
        return None
    for key in ("type", "task"):
        if isinstance(row.get(key), str) and _NOT_PLANNER.search(row[key]):
            return None
    caps = row.get("capabilities")
    if isinstance(caps, dict):
        if caps.get("vision") is False:
            return None
        caps = [k for k, v in caps.items() if v is True]
    features = {k for k in caps if isinstance(k, str)} if isinstance(caps, list) else set()
    inputs = row.get("input_modalities")
    if isinstance(inputs, list):
        if "image" not in inputs:
            return None
        features.add("image")
    vision = 2 if features & {"image", "vision"} else int(bool(_VISION.search(model.rsplit("/", 1)[-1])))
    return 2 * vision + int(bool(features & {"tools", "tool_use", "function_calling"}))


def _probe(port, decisions=None):
    """Reuse the same listing for both purposes, without weakening planner filters."""
    found = {}
    try:
        rows = _listing(port)
    except (OSError, ValueError, RecursionError, h11.ProtocolError):
        return found
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            model = model_id(row.get("id"))
        except ValueError:
            continue
        server = _PORTS[port]
        owner = row.get("owned_by")
        if server == "openai-compatible" and isinstance(owner, str) and owner.lower() in ("vllm", "omlx"):
            server = owner.lower()
        target = Target(server, default_url(server), model)
        if decisions is not None and not (row.get("remote_host") or row.get("remote_model")):
            # Decision and text-only models can answer choices but are not planners.
            tags = (model, row.get("task"), row.get("type"))
            if not any(isinstance(v, str) and _NON_CHOICE.search(v) for v in tags):
                decisions.add(target)
        rank = _rank(row, model)
        if rank is None:
            continue
        # A repeated ID on the same origin is one endpoint, even if an owner field is missing.
        old = found.get(model)
        if old is None or rank > old[1]:
            found[model] = (target, rank)
    return dict(found.values())


def _status(command, timeout):
    # Match the Studio-bound runtime's home for installed speech packs. No shell,
    # search path, proxy, provider overrides, tokens, WSLENV or interactive stdin.
    env = {k: os.environ[k] for k in ("SystemRoot", "SystemDrive", "WINDIR", "HOME", "USERPROFILE",
                                      "APPDATA", "LOCALAPPDATA") if k in os.environ}
    if any(v.startswith(("\\\\", "//")) for v in env.values()):
        return ""
    try:
        reply = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=timeout, check=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = reply.stdout
        if len(data) > 16384:
            return ""
        encoding = "utf-16-le" if b"\x00" in data or data.startswith(b"\xff\xfe") else "utf-8-sig"
        return data.decode(encoding).removeprefix("\ufeff")
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""


def _wsl():
    if sys.platform != "win32":
        return ()
    root = PureWindowsPath(os.environ.get("SystemRoot", ""))
    if not root.is_absolute() or not re.fullmatch(r"[a-zA-Z]:", root.drive) or ".." in root.parts:
        return ()
    program = root / ("Sysnative" if "PROCESSOR_ARCHITEW6432" in os.environ else "System32") / "wsl.exe"
    output = _status([str(program), "--list", "--running", "--quiet"], 1.5)
    names = (line.strip() for line in output.splitlines())
    return tuple(dict.fromkeys(n for n in names if re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,95}", n)))


def _freefall():
    try:
        cfg = companion.ready(companion.ROOT)
        if not cfg:
            return False, False, ()
        if cfg.get("local_stt") is not True:
            return True, False, ()
        python = companion.python_path(companion.ROOT, cfg)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
        return False, False, ()
    status = _status([str(python), *companion.FLAGS, "-m", "freefall", "speech-model", "status"], 4)
    lines = set(status.splitlines())
    if lines & {"needs-runtime", "unavailable"}:
        return True, False, ()
    return True, True, tuple(spec for spec in BUNDLED_STT if f"{spec} ready" in lines)


def discover() -> Discovery:
    """Run off the UI thread. Equal best ranks require an explicit choice."""
    with ThreadPoolExecutor(max_workers=len(_PORTS) + 2) as pool:
        wsl = pool.submit(_wsl)
        freefall = pool.submit(_freefall)
        choices = {port: set() for port in _PORTS}
        probes = [pool.submit(_probe, port, choices[port]) for port in _PORTS]
        decision = companion.decision_status()
        scores = {target: rank for probe in probes for target, rank in probe.result().items()}
    planners = tuple(sorted(scores, key=lambda x: (-scores[x], x.server, x.model.casefold(), x.model)))
    ambiguous = len(planners) > 1 and scores[planners[0]] == scores[planners[1]]
    recommended = planners[0] if planners and not ambiguous else None
    enabled, local_stt, speech = freefall.result()
    candidates = tuple(sorted((t for rows in choices.values() for t in rows),
                              key=lambda t: ("decision" not in t.model.casefold(), t.model.casefold(), t.url, t.model)))
    return Discovery(planners, recommended, ambiguous, enabled, local_stt, speech, wsl.result(), decision, candidates)
