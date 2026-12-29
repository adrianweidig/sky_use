"""Local connection editor. Discovery is read-only. Only a tested choice can replace the binding."""
from __future__ import annotations

import os
from pathlib import Path

from .config import CustomDecision, model_file
from .connection import PublishedDecision, assert_current, discover, local_decider
from .studio_launcher import _check_path, _exists
from .studio_local_endpoint import endpoint, model_id


def current() -> tuple[Path, CustomDecision | None]:
    path = model_file()
    _check_path(path)
    if not _exists(path):
        return path, None
    if path.stat().st_size > 16384:
        raise ValueError("config")
    cfg = CustomDecision.model_validate_json(path.read_text(encoding="utf-8-sig"))
    if not local_decider(cfg):
        raise ValueError("remote")
    return path, cfg


def published():
    """Never turn a short-lived manager lease into a permanent connection."""
    if "SKYUSE_MODEL_CONFIG" in os.environ:
        return None
    status, cfg = discover()
    if status != "ready" or not local_decider(cfg):
        return None
    try:
        model_id(cfg.model)
    except ValueError:
        return None
    return cfg


def candidate(url, model, protocol="openai", token_env="", checkpoint="", *, previous=None):
    url = url.strip().rstrip("/")
    # Accept both the base URL and a complete URL copied from server settings.
    for route, name in (("/v1/decide", "decide"), ("/v1/systemone", "systemone"),
                        ("/v1/chat/completions", "openai")):
        if url.endswith(route):
            protocol = name
            url = url.removesuffix(route)
            break
    url = endpoint(url)
    if protocol == "decide":
        url = url.removesuffix("/v1")
    model = model_id(model.strip())
    fields = dict(url=url, model=model, protocol=protocol, token_env=token_env.strip(),
                  checkpoint=checkpoint.strip(), timeout_s=3 if protocol == "decide" else 15)
    # Retain CLI performance settings only for the same endpoint. Credentials
    # are never filled in for a discovered or changed host.
    if previous and (previous.url.rstrip("/").removesuffix("/v1"), previous.model, previous.protocol) == (
            url.removesuffix("/v1"), model, protocol):
        fields.update(timeout_s=previous.timeout_s, live=previous.live, compact_vision=previous.compact_vision)
    cfg = CustomDecision(**fields)
    if not local_decider(cfg):
        raise ValueError("local_only")
    return cfg


def check(cfg):
    """Exercise the actual choice API in both directions. No screen, speech or input."""
    from .text_choice import choose
    if type(cfg) not in (CustomDecision, PublishedDecision) or not local_decider(cfg):
        raise ValueError("local_only")
    probe = cfg.model_copy(update={"timeout_s": min(cfg.timeout_s, 8)})
    for color in ("Red", "Blue"):
        reply = choose(probe, "Current color: " + color, "What is the current color?",
                       ["Red", "Blue"], keys=["RED", "BLUE"])
        if reply["choice"] != color:
            raise ValueError("mismatch")


def commit(before, cfg):
    """Called on the UI thread after a successful check, never from a cancelled worker."""
    from setup_model import save
    if before != current():
        raise ValueError("changed")
    path, previous = before
    if cfg is None:
        if previous is None or "SKYUSE_MODEL_CONFIG" in os.environ:
            raise ValueError("managed")
        path.unlink()
    elif type(cfg) is PublishedDecision and previous is None and local_decider(cfg):
        assert_current(cfg)
    elif type(cfg) is CustomDecision and local_decider(cfg):
        save(path, cfg.model_dump(exclude=set() if cfg.compact_vision else {"compact_vision"}))
    else:
        raise ValueError("local_only")
