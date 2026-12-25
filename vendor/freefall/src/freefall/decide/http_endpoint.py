"""Parse the explicit, keyless local decision spec without opening any connection."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..config import ConfigError, _is_loopback, split_spec


@dataclass(frozen=True)
class Endpoint:
    url: str
    wire: str
    model: str = ""


def _url(value: str) -> str:
    # Parse a small allow-list, then construct the request from validated
    # components. No userinfo, escapes, query strings, fragments, dot segments,
    # backslashes, zone IDs or hostnames subject to DNS search paths.
    invalid = "Use an explicit loopback HTTP(S) URL and port for the http: decider."
    if not isinstance(value, str) or not re.fullmatch(
        r"https?://(?:127(?:\.[0-9]{1,3}){3}|\[::1\]|localhost):[1-9][0-9]{0,4}(?:/[a-zA-Z0-9_./~-]*)?", value
    ):
        raise ConfigError(invalid)
    parts = urlsplit(value)
    try:
        port = parts.port
    except ValueError:
        raise ConfigError(invalid) from None
    if not _is_loopback(parts.hostname) or not port or "//" in parts.path or any(
        p in (".", "..") for p in parts.path.split("/")
    ):
        raise ConfigError(invalid)
    host = parts.hostname
    if host == "localhost":
        host = "127.0.0.1"  # never let a hosts-file override redirect local evidence
    if host == "::1":
        host = "[::1]"
    return f"{parts.scheme}://{host}:{port}{parts.path}"


def resolve(rest: str, cfg) -> Endpoint:
    """The full URL selects typed JSON. A named System One model needs its own explicit base."""
    if not isinstance(rest, str) or not rest or len(rest) > 250 or rest.lower().endswith((":cloud", "-cloud")):
        raise ConfigError("The http: decider needs an explicit local URL or model.")
    if "://" in rest:
        return Endpoint(_url(rest), "typed")
    if rest == "Cloudflare/clef-flash":
        wire, model = "criteria", rest
    elif rest == "laya":
        wire, model = "jev", rest
    else:
        wire, _, model = rest.partition(":")
    if wire not in ("choice", "criteria", "jev") or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./-]{0,127}", model):
        raise ConfigError("Use http:criteria:<model>, http:choice:<model> or http:jev:<model> for System One.")
    configured = cfg.base_urls.get("http", "")
    env = os.environ.get("FREEFALL_HTTP_BASE_URL", "")
    if configured and env and configured.rstrip("/") != env.rstrip("/"):
        raise ConfigError("Conflicting local http: decision endpoints. Choose a single explicit address.")
    base = _url(env or configured).rstrip("/")
    if urlsplit(base).path not in ("", "/v1", "/v1/systemone"):
        raise ConfigError("The local System One base must have no path, /v1 or /v1/systemone.")
    base = base.removesuffix("/systemone").removesuffix("/v1")
    return Endpoint(base + "/v1/systemone", wire, model)


def allowed(spec: str, cfg) -> bool:
    """A wildcard must never allow an MCP caller to pick an arbitrary local service."""
    kind, rest = split_spec(spec)
    if kind != "http" or not rest:
        return False
    if not any(
        isinstance(item, str) and split_spec(item) == (kind, rest) for item in (cfg.decider, *cfg.allowed_deciders)
    ):
        return False
    try:
        resolve(rest, cfg)
    except (TypeError, ValueError):
        return False
    return True
