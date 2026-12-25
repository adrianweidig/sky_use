"""Explicit hosted Live choices. Each pins one service and one protocol.

References, pricing assumptions and limits are in docs/voice-issues.md.
No planner alias selects these adapters. The companion must explicitly
name the Live model and keep its other screen consumers on this machine.
"""

from __future__ import annotations

import asyncio
import json
import math
import ssl
from urllib.parse import urlencode

import certifi

from ..providers.base import ProviderError
from ..safety.egress import require_hosted_realtime
from .base import LiveEvent, tool_event
from .local_realtime import _DirectSocket
from .openai import OpenAIRealtimeBackend


class HostedRealtime(OpenAIRealtimeBackend):
    """Wait for the server to accept the tool and modality contract before streaming."""

    endpoint: str
    models: frozenset[str]
    planner_origin: str
    disclosure: str

    def __init__(
        self, model: str, *, api_key: str, silence_ms: int = 300, speak: bool = False, voice: str | None = None
    ):
        if model not in self.models:
            raise ValueError(f"Unsupported {self.vendor} Live model. Choose one of {', '.join(sorted(self.models))}.")
        if not api_key or not api_key.isascii() or not api_key.isprintable() or any(c.isspace() for c in api_key):
            raise ProviderError(f"Missing or invalid {self.vendor} API key")
        super().__init__(model, api_key=api_key, base_url=self.endpoint, silence_ms=silence_ms, speak=speak, voice=voice)
        self._selected = model

    def _query(self) -> dict[str, str]:
        return {"model": self.model}

    def url(self) -> str:
        if self.model != self._selected or self.base_url != type(self).endpoint:
            raise ValueError("Live binding changed. Start a new session.")
        return type(self).endpoint + "?" + urlencode(self._query())

    def _dial(self, url: str):
        if url != self.url():
            raise ValueError("Live binding changed. Start a new session.")
        return _DirectSocket(
            url,
            ssl=ssl.create_default_context(cafile=certifi.where()),
            additional_headers={"Authorization": f"Bearer {self._key}"},
            proxy=None,
            max_size=16 << 20,
            open_timeout=10,
            close_timeout=1,
        )

    async def connect(self, system, tools) -> None:
        try:
            await super().connect(system, tools)
            async with asyncio.timeout(10):
                for _ in range(16):
                    if self._ws is None:
                        raise ProviderError("Realtime WebSocket is not connected")
                    event = json.loads(await self._ws.recv())
                    kind = event.get("type") if isinstance(event, dict) else None
                    if kind == "session.updated":
                        return
                    if kind in ("session.created", "conversation.created", "openrouter.session.started"):
                        continue
                    if kind == "openrouter.session.cost":
                        self.provider_event(event)
                        continue
                    break
            raise ProviderError(f"{self.vendor} did not confirm the requested Live settings.")
        except BaseException:
            await self.close()
            raise


class GrokVoice(HostedRealtime):
    """Speech and textual tools only. No desktop image transport."""

    vendor = "xai"
    endpoint = "wss://api.grok.com/v1/realtime"
    planner_origin = "https://api.grok.com/v1"
    models = frozenset({"grok-voice-3.0", "grok-voice-latest"})
    accepts_frames = False
    max_fps = burst_fps = 0.0
    prefers_crops = False
    function_call_event = "response.function_call_arguments.done"
    disclosure = "Grok Voice receives microphone audio, text and tool results. It receives no screen images."

    def __init__(self, model: str, **kw):
        super().__init__(model, **kw)
        # Grok owns the VAD threshold. Do not guess its quiet tail.
        self.silence_ms = None
        self._text_messages = 0
        self._calls: dict[str, str] = {}

    def session_update(self, system, tools) -> dict:
        pcm = {"type": "audio/pcm", "rate": 24000}
        return {
            "type": "session.update",
            "session": {
                "instructions": system,
                **({"voice": self.voice} if self.speak and self.voice else {}),
                "reasoning": {"effort": "none"},
                "turn_detection": {"type": "server_vad"},
                "audio": {
                    "input": {"format": pcm, "transcription": {"model": "grok-transcribe"}},
                    "output": {"format": pcm},
                },
                "tools": super().session_update(system, tools)["session"]["tools"],
            },
        }

    def provider_event(self, event: dict) -> LiveEvent | None:
        if event["type"] == "conversation.item.input_audio_transcription.updated":
            transcript = event.get("transcript")
            if isinstance(transcript, str):
                return LiveEvent("transcript_in", text=transcript, args={"replace": True})
        if event["type"] == self.function_call_event:
            cid = event.get("call_id")
            if not isinstance(cid, str) or not cid or len(cid) > 256:
                return LiveEvent("error", text="Missing Live tool call ID")
            call = tool_event(event)
            if call.kind == "tool_call":
                if len(self._calls) >= 64:
                    return LiveEvent("error", text="Too many pending Live calls")
                self._calls[cid] = event.get("response_id") or self._active_id
            return call
        if event["type"] in ("response.done", "response.cancelled"):
            response = event.get("response")
            if not isinstance(response, dict):
                response = {}
            if event["type"] == "response.cancelled" or response.get("status") in ("cancelled", "canceled"):
                rid = event.get("response_id") or response.get("id") or self._active_id
                self._calls = {key: value for key, value in self._calls.items() if value != rid}
                if rid == self._active_id:
                    self._pending_create = False
        return None

    async def _create_response(self) -> None:
        # A reply may finish before the other tools requested in the same
        # response. Continue exactly once after every result has been sent.
        if self._calls:
            self._pending_create = True
            return
        await super()._create_response()

    async def send_tool_result(self, call_id: str, name: str, result: dict) -> None:
        async with self._turn_lock:
            if call_id not in self._calls:
                return
            item = {"type": "function_call_output", "call_id": call_id, "output": json.dumps(result)}
            await self._send({"type": "conversation.item.create", "item": item})
            self._calls.pop(call_id, None)
            await self._create_response()

    async def send_frame(self, frame, note: str = "") -> bool:
        return False

    async def _send(self, payload: dict) -> None:
        await super()._send(payload)
        if payload["type"] == "conversation.item.create" and payload["item"]["type"] == "message":
            self._text_messages += 1

    def estimated_cost(self, minutes: float) -> float:
        # With server VAD the whole session is metered. Function results are exempt.
        return round(minutes * 0.08 + self._text_messages * 0.004, 6)


class OpenRouterRealtime(HostedRealtime):
    """OpenRouter's OpenAI GA route. Deliberately excludes other wire dialects."""

    vendor = "openrouter"
    endpoint = "wss://openrouter.ai/api/alpha/realtime"
    planner_origin = "https://openrouter.ai/api/v1"
    models = frozenset({"openai/gpt-realtime-2.1", "openai/gpt-realtime-2.1-mini"})
    disclosure = (
        "OpenRouter relays microphone audio, screen images, text and tool results to OpenAI. "
        "Caller transcription is billed separately."
    )

    def __init__(self, model: str, **kw):
        super().__init__(model, **kw)
        self.transcribe = "gpt-transcribe"
        self._cost: float | None = None

    def _query(self) -> dict[str, str]:
        route = {"order": ["openai"], "only": ["openai"], "allow_fallbacks": False}
        return {"model": self.model, "provider": json.dumps(route, separators=(",", ":"))}

    def provider_event(self, event: dict) -> LiveEvent | None:
        if event["type"] == "openrouter.session.cost":
            amount = event.get("cost_dollars")
            try:
                n = float(amount) if type(amount) is str or type(amount) is int or type(amount) is float else -1
            except (ValueError, OverflowError):
                n = -1
            # Cumulative total, never an increment. Missing attribution is unknown.
            self._cost = n if math.isfinite(n) and n >= 0 else None
        return None

    def estimated_cost(self, minutes: float) -> float | None:
        return self._cost


def create(vendor: str, model: str, config, **kw) -> HostedRealtime:
    cls = {"xai-realtime": GrokVoice, "openrouter-realtime": OpenRouterRealtime}[vendor]
    require_hosted_realtime(f"{vendor}:{model}", config)
    if config.base_url_unchecked(vendor) or config.base_url_unchecked(cls.vendor) != cls.planner_origin:
        raise ValueError(f"{vendor} requires the official service and a separate Live selection.")
    return cls(model, api_key=config.api_key(cls.vendor), **kw)
