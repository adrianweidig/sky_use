"""OpenAI-compatible Chat Completions streaming: Ollama, LM Studio, vLLM, any
server that speaks /v1/chat/completions. OpenRouter subclasses this."""

from __future__ import annotations

import json
from contextlib import aclosing
from typing import Any, AsyncIterator, Sequence
from urllib.parse import urlsplit

from ..commands import LINE_BREAKS, model_space, quote
from ..config import _is_loopback
from ..redact import redact_provider_text
from ._http import sse_json
from .base import Frame, Message, ProviderError, StreamTiming, ToolSpec, token_count

OLLAMA_PORT = 11434
# Thinking off on Ollama. /v1/chat/completions reads `reasoning_effort`
# ("none" turns thinking off; GPT-OSS maps it to "low"); the native /api/chat
# reads `think`. Ollama ignores fields it does not know, so both are sent and
# whichever this Ollama version reads takes effect.
OLLAMA_THINK_OFF = {"reasoning_effort": "none", "think": False}


def build_payload(model: str, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict:
    out: list[dict] = [{"role": m.role, "content": m.content} for m in messages]
    if images:
        if not out or out[-1]["role"] != "user":
            out.append({"role": "user", "content": ""})
        text = out[-1]["content"]
        parts: list[dict] = [{"type": "image_url", "image_url": {"url": f.data_url()}} for f in images]
        if text:
            parts.append({"type": "text", "text": text})
        out[-1]["content"] = parts
    return {
        "model": model,
        "messages": out,
        "stream": True,
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream_options": {"include_usage": True},
    }


def endpoint_url(base_url: str, route: str) -> str:
    """Resolve a route against an API base or a complete Chat Completions URL."""
    base = urlsplit(base_url)
    prefix = base.path.rstrip("/").removesuffix("/chat/completions")
    return base._replace(path=f"{prefix}/{route}").geturl()


class OpenAICompatibleProvider:
    supports_images = True
    supports_audio_in = False
    vendor = "openai-compatible"

    def __init__(
        self,
        model: str,
        api_key: str | None,
        base_url: str,
        vendor: str | None = None,
        think_off: bool = False,
        reasoning_effort: str = "",
    ):
        if vendor:
            self.vendor = vendor
        # Ollama thinking models spend seconds thinking before the first
        # command line; off unless config keeps it on (is_ollama, create).
        self.think_off = think_off
        # Config reasoning_effort, only from create() below: the OpenRouter,
        # DeepSeek and Vercel subclasses build their own and never send it.
        self.reasoning_effort = reasoning_effort.strip()
        self.model = model
        self.name = f"{self.vendor}:{model}"
        self._key = api_key
        self.base_url = base_url
        self.timing = StreamTiming()
        self.coordinate_space = model_space(model)

    def headers(self) -> dict[str, str]:
        h = {"content-type": "application/json"}
        if self._key:
            h["authorization"] = f"Bearer {self._key}"
        return h

    def payload(self, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict:
        p = build_payload(self.model, messages, images, max_tokens)
        if self.think_off:
            p.update(OLLAMA_THINK_OFF)
        elif self.reasoning_effort:
            p["reasoning_effort"] = self.reasoning_effort
        return p

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self.base_url:
            raise ProviderError(f"no base URL for {self.vendor}")
        self.timing = StreamTiming()
        events = sse_json(
            endpoint_url(self.base_url, "chat/completions"),
            headers=self.headers(),
            payload=self.payload(messages, images, max_tokens),
            timing=self.timing,
            base_url=self.base_url,
            model_spec=self.name,
        )
        async with aclosing(events):
            async for ev in events:
                if "error" in ev:
                    err = ev["error"]
                    msg = err.get("message", "") if isinstance(err, dict) else str(err)
                    raise ProviderError(f"{self.vendor} error: {redact_provider_text(msg)[:200]}")
                for choice in ev.get("choices") or []:
                    if choice.get("finish_reason") == "length":
                        self.timing.truncated = True
                    delta = choice.get("delta") or {}
                    text = delta.get("content")
                    # Count presence only. Never include a reasoning fragment in
                    # the command stream, the log or the error message.
                    if text:
                        self.timing.reasoning_only = False
                        self.timing.mark_token()
                        yield text
                    elif self.timing.first_token_at is None and (delta.get("reasoning_content") or delta.get("reasoning")):
                        self.timing.reasoning_only = True
                usage = ev.get("usage")
                if isinstance(usage, dict):
                    self.timing.input_tokens = usage.get("prompt_tokens")
                    self.timing.output_tokens = usage.get("completion_tokens")
                    self.timing.thinking_tokens = token_count(usage.get("completion_tokens_details"), "reasoning_tokens")
        self.timing.mark_done()


# Tool arguments that already hold a whole command line.
_LINE_ARGS = ("line", "command")


def _arg(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (int, float)):
        return str(value)
    return quote(str(value))


def tool_call_line(name: str, arguments: str, tools: Sequence[ToolSpec] = ()) -> str:
    """One command line for a function call: the verb, then its arguments in
    the order the tool declares them (numbers bare, text quoted)."""
    name = name.strip()
    try:
        args = json.loads(arguments) if arguments.strip() else {}
    except json.JSONDecodeError:
        args = {}
    if not isinstance(args, dict):
        args = {}
    for key in _LINE_ARGS:
        if isinstance(args.get(key), str) and len(args) == 1:
            return args[key].strip()
    spec = next((t for t in tools if t.name == name), None)
    order = list((spec.parameters.get("properties") or {}) if spec else ())
    order += [k for k in args if k not in order]
    parts = [name] + [_arg(args[k]) for k in order if k in args and args[k] is not None]
    return " ".join(parts)


# Some Chat Completions routes translate the line language into native calls
# even with no supplied tools. Preserve only unambiguous desktop primitives.
_NATIVE_ACTIONS = {
    "click": ("x", "y"), "move": ("x", "y"), "double": ("x", "y"),
    "type": ("text",), "press": ("key",), "open": ("app",), "done": ("text",),
}


def _gateway_line(name: str, arguments: str, tools: Sequence[ToolSpec]) -> str:
    try:
        args = json.loads(arguments)
        if not isinstance(args, dict):
            raise ValueError
    except ValueError:
        raise ProviderError("Gateway returned incomplete tool arguments") from None
    if tools:
        if not any(t.name == name for t in tools):
            raise ProviderError("Gateway returned an unrequested tool")
    else:
        fields = _NATIVE_ACTIONS.get(name)
        if not fields or set(args) != set(fields):
            raise ProviderError("Gateway returned an unrequested tool")
        for field in fields:
            value = args[field]
            if field in {"x", "y"}:
                if type(value) is not int or not 0 <= value <= 65535:
                    raise ProviderError("Invalid gateway coordinate")
            elif type(value) is not str:
                raise ProviderError("Invalid gateway text")
        args = {field: args[field] for field in fields}
    line = tool_call_line(name, json.dumps(args), tools)
    if not line or any(c in LINE_BREAKS for c in line):
        raise ProviderError("Expected one command per tool call")
    return line


class ToolChatProvider(OpenAICompatibleProvider):
    """OpenAI-compatible gateways supporting explicitly requested tool calls."""

    def request(
        self, messages: list[Message], images: Sequence[Frame], tools: Sequence[ToolSpec], max_tokens: int
    ) -> dict:
        p = self.payload(messages, images, max_tokens)
        if tools:
            p["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters or {"type": "object", "properties": {}},
                    },
                }
                for t in tools
            ]
            p["tool_choice"] = "auto"
        return p

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self.base_url:
            raise ProviderError(f"no base URL for {self.vendor}")
        self.timing = StreamTiming()
        calls: dict[int, dict[str, str]] = {}  # index -> {"name", "arguments"}
        events = sse_json(
            endpoint_url(self.base_url, "chat/completions"),
            headers=self.headers(),
            payload=self.request(messages, images, tools, max_tokens),
            timing=self.timing,
            base_url=self.base_url,
            model_spec=self.name,
        )
        async with aclosing(events):
            async for ev in events:
                if "error" in ev:
                    err = ev["error"]
                    msg = err.get("message", "") if isinstance(err, dict) else str(err)
                    raise ProviderError(f"{self.vendor} error: {redact_provider_text(msg)[:200]}")
                for choice in ev.get("choices") or []:
                    delta = choice.get("delta") or {}
                    text = delta.get("content")
                    # Count presence only. Never include a reasoning fragment in
                    # the command stream, the log or the error message.
                    if text:
                        self.timing.reasoning_only = False
                        self.timing.mark_token()
                        yield text
                    elif self.timing.first_token_at is None and (delta.get("reasoning_content") or delta.get("reasoning")):
                        self.timing.reasoning_only = True
                    for tc in delta.get("tool_calls") or []:
                        slot = calls.setdefault(int(tc.get("index", len(calls))), {"name": "", "arguments": ""})
                        fn = tc.get("function") or {}
                        slot["name"] += fn.get("name") or ""
                        slot["arguments"] += fn.get("arguments") or ""
                    if choice.get("finish_reason") == "length":
                        self.timing.truncated = True
                usage = ev.get("usage")
                if usage:
                    self.timing.input_tokens = usage.get("prompt_tokens")
                    self.timing.output_tokens = usage.get("completion_tokens")
                    self.timing.thinking_tokens = token_count(usage.get("completion_tokens_details"), "reasoning_tokens")
        # A partial function-call payload is not an executable command.
        if not self.timing.truncated:
            # Validate the whole group before emitting its first command.
            lines = [_gateway_line(c["name"], c["arguments"], tools) for _, c in sorted(calls.items())]
            for line in lines:
                self.timing.mark_token()
                self.timing.reasoning_only = False
                yield "\n" + line + "\n"
        self.timing.mark_done()


def is_ollama(vendor: str, base_url: str) -> bool:
    """The `ollama:` spec, or any compatible spec at Ollama's port on this Mac."""
    if vendor == "ollama":
        return True
    try:
        parts = urlsplit(base_url)
        return parts.port == OLLAMA_PORT and _is_loopback(parts.hostname)
    except ValueError:
        return False


def create(model: str, config, vendor: str = "openai-compatible") -> OpenAICompatibleProvider:
    key_vendor = vendor if vendor in config.key_envs else "openai-compatible"
    base_url = config.base_url(vendor)
    think_off = is_ollama(vendor, base_url) and not config.ollama_think(model)
    return OpenAICompatibleProvider(
        model,
        config.api_key(key_vendor),
        base_url,
        vendor=vendor,
        think_off=think_off,
        reasoning_effort=config.reasoning_effort,
    )
