"""Named provider adapters, run in the managed companion, never in the recorder."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from . import provider_routes as routes


def credential(vendor, op="get", value=None):
    if vendor not in routes.KEYS or op not in ("get", "set", "remove"):
        raise ValueError("invalid_account")
    if os.name == "nt":
        import win32cred as cred
        import pywintypes
        name = "SkyUse/Provider/" + vendor
        if op == "set":
            if (not isinstance(value, str) or not 1 <= len(value) <= 1200 or not value.isascii()
                    or not value.isprintable() or any(c.isspace() for c in value)):
                raise ValueError("invalid_key")
            cred.CredWrite(dict(Type=cred.CRED_TYPE_GENERIC, TargetName=name, UserName=vendor,
                                CredentialBlob=value,
                                Persist=cred.CRED_PERSIST_LOCAL_MACHINE), 0)
            return
        try:
            if op == "remove":
                cred.CredDelete(name, cred.CRED_TYPE_GENERIC, 0)
                return
            data = cred.CredRead(name, cred.CRED_TYPE_GENERIC, 0)["CredentialBlob"]
            if data:
                return data.decode("utf-16-le") if isinstance(data, bytes) else data
        except pywintypes.error as exc:
            if exc.winerror != 1168:  # ERROR_NOT_FOUND
                raise
    elif op != "get":
        raise ValueError("use_environment")
    return next((os.environ[k] for k in routes.KEYS[vendor] if os.environ.get(k)), None)


def cloud_config(spec, *, live=False):
    """No user-configured fallback, endpoint override, remote STT or browser lane."""
    from freefall.config import Config
    vendor, _ = routes.parse(spec)

    class Chosen(Config):
        _skyuse_external = spec

        def api_key(self, name):
            if name != vendor or vendor == "codex":
                return None
            return credential(vendor)

        def base_url_unchecked(self, name):
            return self.base_urls.get(name, "") if name == vendor else ""

    cfg = Chosen(provider=spec, decider="local", key_envs={vendor: list(routes.KEYS.get(vendor, ()))}, fallback=[], allowed_providers=[],
                 allowed_deciders=[], app_notes=False, log_sessions=False, dry_run=not live,
                 drive_allowed=live, stt="off", live_provider="", pointer="", grounder="",
                 confirmations=True, risk_check="mutating", mcp_servers={}, browser_lane={})
    if vendor != "codex" and (not cfg.base_url(vendor).startswith("https://") or not cfg.api_key(vendor)):
        raise ValueError("provider_key_missing")
    cfg.ring_size = min(cfg.ring_size, 16)
    return cfg


def adapter(spec, *, advice=True, config=None):
    from freefall.providers import get_provider
    vendor, model = routes.parse(spec)
    if vendor == "codex":
        from .provider_codex import adapter as codex
        return codex(model, advice=advice)
    return get_provider(spec, config or cloud_config(spec))


def brain(factory, cfg, provider=None, decider=None, planning=False,
          model=None, region_frame=None, selection=None):
    from freefall.server.session import NoModel
    spec = cfg._skyuse_external
    if (provider not in (None, spec) or cfg.provider != spec or cfg.decider != "local"
            or decider not in (None, "local") or cfg.fallback
            or model is not None and type(model) is not NoModel):
        raise ValueError("provider_selection_changed")
    if model is None:
        model = adapter(spec, advice=False, config=cfg)
    return factory(provider, decider, planning=planning, model=model,
                   region_frame=region_frame, selection=selection)


async def text_answer(spec, text):
    from freefall.local_model import Message
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 6000 or "\0" in text:
        raise ValueError("invalid_text")
    if spec:
        client = adapter(spec)
    else:
        from . import local_vision
        client = local_vision.planner.adapter(local_vision.saved())
    messages = [Message("system", "Answer the question in the user's language. You have no tools and cannot "
                        "perform actions. Give a clear answer in plain text."), Message("user", text)]
    async with asyncio.timeout(105):
        answer = "".join([p async for p in client.stream(messages, images=[], max_tokens=1500)]).strip()
    if not answer or len(answer) > 32768:
        raise ValueError("invalid_response")
    return answer


async def operation(request):
    op, spec, text = request
    if op in ("set", "remove"):
        credential(spec, op, text)
        return "saved" if op == "set" else "removed"
    if op == "ask":
        return await text_answer(spec, text)
    if op != "check":
        raise ValueError("invalid_operation")
    if not spec:
        from .local_vision import saved
        saved()
        return "local"
    vendor, model = routes.parse(spec)
    if vendor == "codex":
        client = adapter(spec)
        try:
            await client.warm()
            return "signed_in"
        finally:
            await client.close()
    if not credential(vendor):
        return "key_missing"
    adapter(spec)
    return "key_present"


def worker():
    # Keep keys, questions and replies out of command lines and task logs.
    try:
        req = json.loads(sys.stdin.buffer.read(100_000))
        value = asyncio.run(operation(req))
        result = {"ok": True, "value": value}
    except Exception as exc:
        known = ("codex_sign_in", "codex_not_installed", "codex_signature", "provider_key_missing",
                 "invalid_key", "invalid_text", "use_environment")
        code = str(exc) if isinstance(exc, ValueError) and str(exc) in known else "unavailable"
        result = {"ok": False, "error": code}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
