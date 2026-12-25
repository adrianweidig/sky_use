"""OpenAI Realtime backend for the always-on session (gpt-realtime-2.1).

One persistent WebSocket with server VAD (barge-in cancels the reply), audio
in at 24 kHz, screen frames as still `input_image` conversation items, and
function calling. Realtime has no video input, so every frame is a separate
image item that stays in the context: we send changed regions when they are
small and delete old image items so the 128K context does not fill up.
"""

from __future__ import annotations

import asyncio
import base64
import json
import ssl
from collections import deque
from contextlib import AbstractAsyncContextManager
from typing import Any, AsyncIterator, Sequence
from urllib.parse import urlencode, urlsplit

import certifi
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from ..config import check_base_url, ws_proxy
from ..providers.base import ProviderError
from ..types import Frame, ToolSpec
from .base import LiveEvent, Usage, audio_event, tool_event


def usage_from(u: dict[str, Any]) -> Usage:
    i = u.get("input_token_details") or {}
    o = u.get("output_token_details") or {}
    out = Usage(
        in_text=int(i.get("text_tokens") or 0),
        in_audio=int(i.get("audio_tokens") or 0),
        in_image=int(i.get("image_tokens") or 0),
        out_text=int(o.get("text_tokens") or 0),
        out_audio=int(o.get("audio_tokens") or 0),
    )
    if not i and u.get("input_tokens"):
        out.in_text = int(u["input_tokens"])
    if not o and u.get("output_tokens"):
        out.out_text = int(u["output_tokens"])
    return out


class OpenAIRealtimeBackend:
    max_fps = 0.5  # every image is a separate item billed on each reply
    # For about 2 s after an act, changed frames (mostly small crops) go out
    # faster so the model sees the result; keep_images bounds what stays billed.
    burst_fps = 2.5
    audio_rate = 24_000
    prefers_crops = True
    keep_images = 2
    vendor = "openai"
    requires_key = True
    function_call_event = "response.output_item.done"
    text_delta_events: tuple[str, ...] = ("response.output_text.delta", "response.output_audio_transcript.delta")
    audio_delta_events: tuple[str, ...] = ("response.output_audio.delta",)

    def __init__(
        self,
        model: str = "gpt-realtime-2.1",
        *,
        api_key: str | None,
        base_url: str = "https://api.openai.com/v1",
        silence_ms: int = 300,
        speak: bool = False,
        transcribe: str | None = "gpt-4o-mini-transcribe",
        voice: str | None = None,
    ):
        if self.requires_key and not api_key:
            raise ProviderError(f"no {self.vendor} API key")
        self.model = model
        self.name = f"{self.vendor}-realtime:{model}"
        self._key = api_key
        self.base_url = base_url.rstrip("/")
        self.silence_ms: int | None = silence_ms
        self.speak = speak
        self.voice = voice
        self.transcribe = transcribe
        self._ws: ClientConnection | None = None
        self._cm: AbstractAsyncContextManager[ClientConnection] | None = None
        self._lock = asyncio.Lock()
        self._turn_lock = asyncio.Lock()
        self._response_active = False
        self._pending_create = False
        self._awaiting_created = False
        self._active_id = ""
        self._finished: deque[str] = deque(maxlen=64)
        self._speech_items: deque[str] = deque(maxlen=64)
        self._images: list[str] = []
        self._crops_since_full = 0
        self._seq = 0
        self.frames_sent = 0
        self.reconnects = 0
        self._last_audio = 0

    def url(self) -> str:
        check_base_url(self.vendor, self.base_url)
        parts = urlsplit(self.base_url)
        if parts.query or parts.fragment:
            raise ValueError("Realtime base URL cannot include a query or fragment")
        scheme = "wss" if parts.scheme == "https" else "ws"
        path = parts.path.removesuffix("/realtime") + "/realtime"
        return parts._replace(scheme=scheme, path=path, query=urlencode({"model": self.model})).geturl()

    def session_update(self, system: str, tools: Sequence[ToolSpec]) -> dict:
        audio_in: dict[str, Any] = {
            "format": {"type": "audio/pcm", "rate": 24000},
            "turn_detection": {
                "type": "server_vad",
                "silence_duration_ms": self.silence_ms,
                "create_response": True,
                "interrupt_response": True,
            },
        }
        if self.transcribe:
            audio_in["transcription"] = {"model": self.transcribe}
        session: dict[str, Any] = {
            "type": "realtime",
            "instructions": system,
            "output_modalities": ["audio"] if self.speak else ["text"],
            "audio": {"input": audio_in},
            "tools": [
                {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters}
                for t in tools
            ],
            "tool_choice": "auto",
        }
        if self.speak and self.voice:
            session["audio"]["output"] = {"voice": self.voice}
        return {"type": "session.update", "session": session}

    def _dial(self, url: str) -> AbstractAsyncContextManager[ClientConnection]:
        return connect(
            url,
            ssl=ssl.create_default_context(cafile=certifi.where()) if url.startswith("wss://") else None,
            additional_headers={"Authorization": f"Bearer {self._key}"},
            max_size=16 << 20,
            proxy=ws_proxy(url),
        )

    async def connect(self, system: str, tools: Sequence[ToolSpec]) -> None:
        self._cm = self._dial(self.url())
        self._ws = await self._cm.__aenter__()
        self._response_active = self._pending_create = self._awaiting_created = False
        self._active_id = ""
        self._speech_items.clear()
        self._finished.clear()
        await self._send(self.session_update(system, tools))
        self._images.clear()
        self._crops_since_full = 0
        self.prefers_crops = False  # no full screen in the new conversation yet

    async def _send(self, payload: dict) -> None:
        ws = self._ws
        async with self._lock:
            if ws is None or ws is not self._ws:
                raise ProviderError("Realtime WebSocket is not connected")
            await ws.send(json.dumps(payload))

    async def send_audio(self, pcm: bytes, rate: int) -> None:
        from .base import resample_pcm16

        await self._send(
            {"type": "input_audio_buffer.append", "audio": base64.b64encode(resample_pcm16(pcm, rate, 24000)).decode()}
        )

    def image_content(self, frame: Frame) -> dict:
        return {"type": "input_image", "image_url": f"data:{frame.mime};base64,{frame.b64()}"}

    async def send_frame(self, frame: Frame, note: str = "") -> bool:
        crop = "crop" in frame.meta
        if crop and (not self._images or not self.prefers_crops):
            return False
        self._seq += 1
        item_id = f"img_{self._seq:06d}"
        content = [self.image_content(frame)]
        if note:
            content.insert(0, {"type": "input_text", "text": note})
        await self._send(
            {
                "type": "conversation.item.create",
                "item": {"id": item_id, "type": "message", "role": "user", "content": content},
            }
        )
        # Crops are relative to the previous update. Keep the whole chain
        # from its full screen, then replace it with a fresh full screen.
        rebase = self._crops_since_full > 0 and not crop
        while self._images and (rebase or len(self._images) >= self.keep_images):
            index = -1 if rebase else 0  # retire dependent crops before their base
            await self._send({"type": "conversation.item.delete", "item_id": self._images[index]})
            self._images.pop(index)
        self._images.append(item_id)
        self._crops_since_full = self._crops_since_full + 1 if crop else 0
        self.prefers_crops = self._crops_since_full + 1 < self.keep_images
        self.frames_sent += 1
        return True

    async def _create_response(self) -> None:
        """One create per idle turn. Reserve the slot before the server acknowledges it."""
        if self._response_active:
            self._pending_create = True
            return
        self._response_active = self._awaiting_created = True
        self._pending_create = False
        try:
            await self._send({"type": "response.create"})
        except BaseException:
            self._response_active = self._awaiting_created = False
            raise

    async def _new_item(self, item: dict) -> None:
        async with self._turn_lock:
            await self._send({"type": "conversation.item.create", "item": item})
            await self._create_response()

    async def send_text(self, text: str) -> None:
        await self._new_item({"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]})

    async def send_tool_result(self, call_id: str, name: str, result: dict) -> None:
        await self._new_item({"type": "function_call_output", "call_id": call_id, "output": json.dumps(result)})

    def provider_event(self, event: dict) -> LiveEvent | None:
        """Allow additional relay or caption events without duplicating turn handling."""
        return None

    async def events(self) -> AsyncIterator[LiveEvent]:
        ws = self._ws
        while ws is not None and ws is self._ws:
            try:
                ev = json.loads(await ws.recv())
            except (TypeError, ValueError):
                yield LiveEvent("error", text="unreadable realtime event")
                continue
            except ConnectionClosed as exc:
                yield LiveEvent("error", text=f"closed ({exc.code})")
                yield LiveEvent("closed")
                return
            if ws is not self._ws:
                return
            if not isinstance(ev, dict) or not isinstance(ev.get("type"), str):
                yield LiveEvent("error", text="unreadable realtime event")
                continue
            kind = ev["type"]
            item = ev.get("item_id")
            if isinstance(item, str) and item:
                if kind in ("input_audio_buffer.speech_started", "input_audio_buffer.committed"):
                    if item not in self._speech_items:
                        self._speech_items.append(item)
                elif kind.startswith("conversation.item.input_audio_transcription."):
                    if item in self._speech_items and item != self._speech_items[-1]:
                        continue
            resp = ev.get("response")
            if not isinstance(resp, dict):
                resp = {}
            rid = ev.get("response_id") or resp.get("id") or ""
            if not isinstance(rid, str) or (rid and rid in self._finished):
                continue
            if kind == "response.created":
                async with self._turn_lock:
                    self._response_active = True
                    self._awaiting_created = False
                    self._active_id = rid
                continue
            stale = bool(rid and self._active_id and rid != self._active_id)
            if stale and kind not in ("response.done", "response.cancelled"):
                continue
            extra = self.provider_event(ev)
            if extra is not None:
                yield extra
                continue
            if kind in self.text_delta_events:
                if isinstance(ev.get("delta"), str):
                    yield LiveEvent("transcript_out", text=ev["delta"])
            elif kind in self.audio_delta_events:
                yield audio_event(ev.get("delta"))
            elif kind == "conversation.item.input_audio_transcription.delta":
                if isinstance(ev.get("delta"), str):
                    yield LiveEvent("transcript_in", text=ev["delta"])
            elif kind == "conversation.item.input_audio_transcription.completed":
                if isinstance(ev.get("transcript"), str):
                    yield LiveEvent("transcript_in", text=ev["transcript"], final=True)
            elif kind == "input_audio_buffer.speech_started":
                yield LiveEvent("activity", active=True)
            elif kind == "input_audio_buffer.speech_stopped":
                yield LiveEvent("activity", active=False)
            elif kind == self.function_call_event:
                if kind == "response.output_item.done":
                    # The argument stream can end even when the call is interrupted.
                    call = ev.get("item")
                    if not isinstance(call, dict):
                        continue
                    if call.get("type") != "function_call" or call.get("status") != "completed":
                        continue
                else:
                    call = ev
                yield tool_event(call)
            elif kind in ("response.done", "response.cancelled"):
                if rid:
                    self._finished.append(rid)
                if not stale:
                    async with self._turn_lock:
                        self._active_id = ""
                        self._response_active = self._awaiting_created = False
                        if self._pending_create:
                            await self._create_response()
                if not stale and (kind == "response.cancelled" or resp.get("status") in ("cancelled", "canceled")):
                    yield LiveEvent("interrupted")
                counts = resp.get("usage")
                if isinstance(counts, dict):
                    try:
                        usage = usage_from(counts)
                    except (AttributeError, TypeError, ValueError, OverflowError):
                        yield LiveEvent("error", text="invalid realtime usage")
                    else:
                        yield LiveEvent("usage", usage=usage)
                if not stale:
                    yield LiveEvent("turn_complete")
            elif kind == "error":
                err = ev.get("error")
                code = err.get("code") if isinstance(err, dict) else None
                async with self._turn_lock:
                    if code == "conversation_already_has_active_response":
                        self._response_active = self._pending_create = True
                        self._awaiting_created = False
                    elif self._awaiting_created:
                        self._response_active = self._awaiting_created = self._pending_create = False
                yield LiveEvent("error", text=str(code or "realtime provider error")[:120])

    async def close(self) -> None:
        cm, self._cm, self._ws = self._cm, None, None
        if cm is not None:
            try:
                await cm.__aexit__(None, None, None)
            except Exception:
                pass


def create(model: str, config, **kw) -> OpenAIRealtimeBackend:
    return OpenAIRealtimeBackend(
        model or "gpt-realtime-2.1",
        api_key=config.api_key("openai"),
        base_url=config.base_url("openai") or "https://api.openai.com/v1",
        **kw,
    )
