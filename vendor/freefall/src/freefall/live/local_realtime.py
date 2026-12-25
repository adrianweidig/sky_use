"""An explicitly configured, keyless local Realtime WebSocket.

The endpoint must implement the realtime event protocol. A conventional
OpenAI-compatible /chat/completions endpoint cannot serve this adapter.
The caller still controls permission to share frames or microphone input.
"""

from __future__ import annotations

import re
import ssl
from urllib.parse import urlencode

from websockets.asyncio.client import connect

from ..config import split_spec
from .openai import OpenAIRealtimeBackend

VENDOR = "local-realtime"
_BASE = re.compile(r"https?://(?:127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})/v1/?")


def local_realtime_url(url: str) -> str:
    """Return a literal loopback origin and fixed base path, never a DNS name."""
    m = _BASE.fullmatch(url) if isinstance(url, str) else None
    if not m or int(m[1]) > 65535:
        raise ValueError("base_urls.local-realtime needs http(s)://127.0.0.1:PORT/v1 or http(s)://[::1]:PORT/v1")
    return url.rstrip("/")


def _validate_model(model: str) -> None:
    if not isinstance(model, str) or not model.strip() or len(model) > 256 or not model.isprintable():
        raise ValueError("local-realtime requires an explicit model name")


def validate_local_realtime(spec: str, config) -> str:
    """Validation is pure and must be possible before opening any stream."""
    if not isinstance(spec, str) or split_spec(spec)[0] != VENDOR:
        raise ValueError("expected local-realtime:<model>")
    _validate_model(split_spec(spec)[1])
    urls = getattr(config, "base_urls", None)
    return local_realtime_url(urls.get(VENDOR, "") if isinstance(urls, dict) else "")


class _DirectSocket(connect):
    # websockets 15 normally follows HTTP redirects during its handshake.
    # Returning the original exception makes the initial host the only host.
    def process_redirect(self, exc: Exception) -> Exception:
        return exc


class LocalRealtimeBackend(OpenAIRealtimeBackend):
    vendor = "local"
    requires_key = False
    max_fps = 2.0
    burst_fps = 4.0
    local = True

    def __init__(
        self, model: str, *, base_url: str, silence_ms: int = 300, speak: bool = False, voice: str | None = None
    ):
        _validate_model(model)
        super().__init__(
            model,
            api_key=None,
            base_url=local_realtime_url(base_url),
            silence_ms=silence_ms,
            speak=speak,
            transcribe=None,
            voice=voice,
        )
        self._binding = (self.base_url, self.model)

    def url(self) -> str:
        if self._binding != (self.base_url, self.model):
            raise ValueError("local-realtime binding changed. Start a new session.")
        address = local_realtime_url(self.base_url)
        return "ws" + address[4:] + "/realtime?" + urlencode({"model": self.model})

    def _dial(self, url: str):
        if url != self.url():
            raise ValueError("local-realtime binding changed. Start a new session.")
        return _DirectSocket(
            url,
            ssl=ssl.create_default_context() if url.startswith("wss://") else None,
            proxy=None,
            max_size=16 << 20,
            open_timeout=5,
            close_timeout=1,
        )


def create(model: str, config, **kw) -> LocalRealtimeBackend:
    from ..safety.egress import require_local_realtime

    spec = f"{VENDOR}:{model}"
    address = validate_local_realtime(spec, config)
    require_local_realtime(spec, config)
    return LocalRealtimeBackend(model, base_url=address, **kw)
