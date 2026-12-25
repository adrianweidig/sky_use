"""One authenticated vLLM planner. Never release a command from a partial response."""
from __future__ import annotations

import asyncio
import json

from .studio_local_endpoint import Target, model_id

_BASE = "http://127.0.0.1:8000/v1"
_REQUEST_LIMIT = 24 * 1024 * 1024
_REPLY_LIMIT = 4 * 1024 * 1024
_DEADLINE = 300


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError
    return obj


def _content(body, model, timing, visible_limit):
    """vLLM sends one JSON object per SSE data line, then a mandatory [DONE]."""
    from freefall.providers.base import token_count

    chunks = []
    stopped = done = False
    for line in body.decode("utf-8").split("\n"):
        line = line.removesuffix("\r")
        if not line or line.startswith(":"):
            continue
        if done or not line.startswith("data:") or len(line) > 131072:
            raise ValueError
        data = line[5:].strip()
        if data == "[DONE]":
            done = True
            continue
        event = json.loads(data, object_pairs_hook=_unique)
        if "error" in event or event["model"] != model:
            raise ValueError
        usage = event.get("usage")
        if isinstance(usage, dict):
            timing.input_tokens = token_count(usage, "prompt_tokens")
            timing.output_tokens = token_count(usage, "completion_tokens")
            timing.thinking_tokens = token_count(usage.get("completion_tokens_details"), "reasoning_tokens")
        choices = event["choices"]
        if choices == [] and stopped and isinstance(usage, dict):
            continue
        if stopped or not isinstance(choices, list) or len(choices) != 1:
            raise ValueError
        choice = choices[0]
        delta = choice["delta"]
        if (choice.get("index", 0) != 0 or delta.get("role") not in (None, "assistant")
                or delta.get("tool_calls") or delta.get("function_call") or delta.get("refusal")):
            raise ValueError
        reason = choice.get("finish_reason")
        if reason is not None:
            timing.truncated = reason == "length"
            if reason != "stop":
                raise ValueError
            stopped = True
        text = delta.get("content")
        if text is not None and not isinstance(text, str):
            raise ValueError
        if text:
            chunks.append(text)
    if not (stopped and done and chunks):
        raise ValueError
    # Reasoning can consume the larger wire budget. Keep the original visible
    # budget when vLLM reports the breakdown, and bound content deltas regardless.
    if len(chunks) > visible_limit or (timing.output_tokens is not None and timing.thinking_tokens is not None
            and timing.output_tokens - timing.thinking_tokens > visible_limit):
        raise ValueError
    return chunks


async def _post(model, payload, key, timing, visible_limit):
    import httpx
    from freefall.providers._http import LOCAL_TIMEOUT

    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json",
               "Accept": "text/event-stream", "Accept-Encoding": "identity"}
    body = bytearray()
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=LOCAL_TIMEOUT) as client:
        async with client.stream("POST", _BASE + "/chat/completions", headers=headers,
                                 content=payload) as reply:
            timing.mark_headers()
            if (reply.status_code != 200
                    or reply.headers.get("content-type", "").partition(";")[0].strip().lower() != "text/event-stream"
                    or reply.headers.get("content-encoding", "identity").lower() != "identity"
                    or int(reply.headers.get("content-length", "0")) > _REPLY_LIMIT):
                raise ValueError
            async for block in reply.aiter_bytes(chunk_size=65536):
                if len(body) + len(block) > _REPLY_LIMIT:
                    raise ValueError
                body.extend(block)
    chunks = _content(body, model, timing, visible_limit)
    text = "".join(chunks)
    if not text.strip() or key in text or len(text.encode("utf-8")) > 65536:
        raise ValueError
    return chunks


def provider(target: Target, credentials, *, probe=False):
    """The host verifies this exact target and resolves its key anew on every call."""
    if (not isinstance(target, Target) or target.server != "vllm" or target.url != _BASE
            or not callable(credentials)):
        raise ValueError("Invalid protected planner.")
    model = model_id(target.model)
    from freefall.providers.base import Frame, ProviderError, StreamTiming
    from freefall.providers.openai_compatible import OpenAICompatibleProvider

    nano = model == "mistral-5-nano"

    class Protected(OpenAICompatibleProvider):
        def _check(self):
            if ((target.server, target.url, target.model) != ("vllm", _BASE, model)
                    or (self.vendor, self.base_url, self.model, self.name) != ("vllm", _BASE, model, "vllm:" + model)):
                raise ValueError

        async def _read(self, messages, images, max_tokens):
            self._check()
            if (type(max_tokens) is not int or not 1 <= max_tokens <= 16384
                    or any(m.role not in ("system", "assistant", "user") or type(m.content) is not str
                           for m in messages) or any(type(image) is not Frame for image in images)):
                raise ValueError
            budget = max(4096, max_tokens) if nano and (probe or max_tokens < 1024) else max_tokens
            data = self.payload(messages, images, budget)
            payload = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if data["model"] != model or len(payload) > _REQUEST_LIMIT:
                raise ValueError
            self._check()
            key = credentials(target)
            if (type(key) is not str or not 1 <= len(key) <= 8192 or not key.isascii()
                    or not key.isprintable() or " " in key):
                raise ValueError
            self._check()
            chunks = await _post(model, payload, key, self.timing, max_tokens)
            self._check()
            return chunks

        async def stream(self, messages, *, images=(), tools=(), max_tokens=800):
            self.timing = StreamTiming()
            try:
                async with asyncio.timeout(_DEADLINE):
                    chunks = await self._read(messages, images, max_tokens)
            except Exception:
                # Do not keep a request, a credential error or a server message
                # anywhere in the exception chain exposed to Freefall.
                chunks = None
            if chunks is None:
                raise ProviderError("Protected local planner request failed.")
            self.timing.mark_token()
            self.timing.mark_done()
            for chunk in chunks:
                yield chunk

    return Protected(model, None, _BASE, vendor="vllm", reasoning_effort="low" if nano else "")
