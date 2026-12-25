"""Provider wire contracts. No network, user desktop, audio or credentials."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from freefall import bench_live, cli
from freefall.config import Config
from freefall.live import TOOLS, LiveAgent, fallbacks, make_backend
from freefall.live import hosted_realtime as hosted
from freefall.providers.base import ProviderError
from freefall.providers.gemini_live import build_setup_message
from freefall.safety import egress
from freefall.server.session import Session
from freefall.types import Frame

GROK = "xai-realtime:grok-voice-3.0"
RELAY = "openrouter-realtime:openai/gpt-realtime-2.1"


class Wire:
    """Same interface as the websocket context manager. Never dials a host."""

    def __init__(self):
        self.outbound = []
        self.inbound = asyncio.Queue()
        self.closed = False

    def queue(self, *rows):
        for row in rows:
            self.inbound.put_nowait(json.dumps(row))

    async def recv(self):
        return await self.inbound.get()

    async def send(self, data):
        self.outbound.append(json.loads(data))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True


@pytest.fixture
def wire(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for service in ("XAI", "OPENROUTER"):
        monkeypatch.setenv(f"{service}_API_KEY", f"fixture-{service}")
        monkeypatch.delenv(f"FREEFALL_{service}_BASE_URL", raising=False)
        monkeypatch.delenv(f"FREEFALL_{service}_REALTIME_BASE_URL", raising=False)
    socket = Wire()
    socket.dial = Mock(return_value=socket)
    monkeypatch.setattr(hosted, "_DirectSocket", socket.dial)
    return socket


def settings(spec, **changes):
    values = dict(provider="fake:test", decider="local", live_provider=spec, stt="off", grounder="")
    return Config(**(values | changes))


def test_serve_live_provider_is_independent_and_opens_no_socket(wire, tmp_path, monkeypatch):
    profile = tmp_path / "trusted.toml"
    profile.write_text('grounder = ""\nlive_provider = "fake:first"\n', encoding="utf-8")
    parser = cli.build_parser()
    serve = ["serve", "--provider", "fake:demo", "--stt", "off", "--decider", "local", "--config", str(profile)]
    monkeypatch.delenv("FREEFALL_LIVE_PROVIDER", raising=False)
    assert cli._config_from_args(parser.parse_args(serve)).live_provider == "fake:first"
    monkeypatch.setenv("FREEFALL_LIVE_PROVIDER", RELAY)
    assert cli._config_from_args(parser.parse_args(serve)).live_provider == RELAY
    cfg = cli._config_from_args(parser.parse_args(serve + ["--live-provider", GROK, "--live-voice", "eve"]))
    assert cfg.live_provider == GROK and cfg.provider == "fake:demo"
    assert cfg.live_voice == "eve"
    assert make_backend(cfg.live_provider, cfg).name == GROK
    wire.dial.assert_not_called()


def test_voice_preset_is_separate_from_playback_and_untrusted_configuration(wire, monkeypatch, tmp_path):
    from freefall import config

    working = tmp_path / "freefall.toml"
    working.write_text('live_voice = "untrusted"\n', encoding="utf-8")
    monkeypatch.setattr(config, "CWD_CONFIG", working)
    monkeypatch.setattr(config, "CONFIG_PATHS", [tmp_path / "missing.toml", working])
    monkeypatch.delenv("FREEFALL_LIVE_VOICE", raising=False)
    assert config.load_config().live_voice == ""
    for service in ("GEMINI", "OPENAI", "DASHSCOPE"):
        monkeypatch.setenv(service + "_API_KEY", "fixture")
    for spec in (GROK, RELAY, "openai-realtime:example", "qwen-realtime:example",
                 "gemini-live:example", "gemini-duplex:example", "local-realtime:example"):
        cfg = settings(spec, live_voice="preset-1")
        cfg.base_urls["local-realtime"] = "http://127.0.0.1:1234/v1"
        for enabled in (False, True):
            backend = make_backend(spec, cfg, speak=enabled)
            if spec.startswith("gemini-live"):
                message = build_setup_message(backend.model, backend.config)
            elif spec.startswith("gemini-duplex"):
                message = backend.voice
            else:
                message = backend.session_update("fixture", [])
            assert ("preset-1" in str(message)) == enabled
    with pytest.raises(ValueError, match="live_voice"):
        make_backend(GROK, settings(GROK, live_voice="line\nbreak"), speak=True)
    wire.dial.assert_not_called()


def test_grok_parallel_results_continue_once_and_cancelled_calls_do_not_resume(wire):
    async def scenario():
        b = make_backend(GROK, settings(GROK))
        wire.queue({"type": "session.updated"})
        await b.connect("fixture", TOOLS)
        messages = b.events()
        call = {"type": "response.function_call_arguments.done", "name": "say", "arguments": "{}"}
        wire.queue({"type": "response.created", "response": {"id": "r1"}},
                   dict(call, response_id="r1", call_id="a"),
                   dict(call, response_id="r1", call_id="b"),
                   {"type": "response.done", "response": {"id": "r1"}})
        assert (await anext(messages)).call_id == "a"
        await b.send_tool_result("a", "say", {"ok": True})
        assert (await anext(messages)).call_id == "b"
        assert (await anext(messages)).kind == "turn_complete"
        assert [e["type"] for e in wire.outbound] == ["session.update", "conversation.item.create"]
        await b.send_tool_result("b", "say", {"ok": True})
        assert [e["type"] for e in wire.outbound[-2:]] == ["conversation.item.create", "response.create"]
        wire.queue({"type": "response.created", "response": {"id": "r2"}},
                   dict(call, response_id="r2", call_id="c"),
                   {"type": "response.done", "response": {"id": "r2", "status": "cancelled"}})
        assert (await anext(messages)).call_id == "c"
        assert (await anext(messages)).kind == "interrupted"
        await b.send_tool_result("c", "say", {"ok": False})
        assert len(wire.outbound) == 4
        await b.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("spec", [GROK, RELAY])
@pytest.mark.parametrize("changes", [
    {"provider": "openai:other"},
    {"decider": "openai:other"},
    {"grounder": "anthropic:other"},
    {"stt": "whisper-local"},
    {"live_provider": "gemini-live:example", "allowed_providers": ["*"]},
    {"fallback": ["openrouter:example"]},
])
def test_no_implicit_routing_or_alternate_screen_path(wire, spec, changes):
    cfg = settings(spec, **changes)
    with pytest.raises(ValueError):
        make_backend(spec, cfg)
    with pytest.raises(ValueError):
        egress.check("live provider", spec, cfg)
    wire.dial.assert_not_called()


@pytest.mark.parametrize("spec", [GROK, RELAY])
def test_keys_and_origins_are_bound_independently_of_text_selection(wire, monkeypatch, spec):
    cfg = settings(spec)
    name = "xai" if spec == GROK else "openrouter"
    assert cli._key_vendor(spec) == name
    assert not egress.is_local("live provider", spec, cfg)
    assert egress.check("live provider", spec, cfg) == spec
    assert fallbacks(spec) == ()
    for service in (name, f"{name}-realtime"):
        key = "FREEFALL_" + service.upper().replace("-", "_") + "_BASE_URL"
        monkeypatch.setenv(key, "https://example.invalid/v1")
        with pytest.raises(ValueError, match="official"):
            make_backend(spec, cfg)
        monkeypatch.delenv(key)
    monkeypatch.delenv(name.upper() + "_API_KEY")
    with pytest.raises(ProviderError, match="key"):
        make_backend(spec, cfg)
    wire.dial.assert_not_called()


@pytest.mark.parametrize("spec", [
    "xai-realtime", "xai:fake", "xai-realtime:grok-voice-3.0?other",
    "openrouter-realtime:random/unreviewed", "openrouter:openai/gpt-realtime-2.1",
])
def test_plain_planners_and_other_dialects_are_not_live(wire, spec):
    with pytest.raises(ValueError):
        make_backend(spec, settings(spec))
    wire.dial.assert_not_called()


@pytest.mark.parametrize("spec", [GROK, RELAY])
def test_refused_handshake_sends_no_media_or_provider_message(wire, spec):
    wire.queue({"type": "session.created"}, {"type": "error", "error": {"message": "untrusted"}})
    b = make_backend(spec, settings(spec))
    with pytest.raises(ProviderError) as error:
        asyncio.run(b.connect("test", TOOLS))
    assert "untrusted" not in str(error.value)
    assert wire.closed and [e["type"] for e in wire.outbound] == ["session.update"]
    assert wire.dial.call_count == 1
    dial = wire.dial.call_args
    service = cli._key_vendor(spec).upper()
    assert dial.kwargs["additional_headers"] == {"Authorization": f"Bearer fixture-{service}"}
    assert dial.kwargs["proxy"] is None and dial.kwargs["ssl"] is not None
    assert "fixture" not in dial.args[0]
    with pytest.raises(ValueError, match="changed"):
        b._dial("wss://example.invalid/v1/realtime")
    b.model = "other"
    with pytest.raises(ValueError, match="changed"):
        b.url()


def test_grok_captions_tools_and_no_screen_pump(wire, monkeypatch):
    async def scenario():
        wire.queue({"type": "session.created"}, {"type": "session.updated"})
        s = Session(settings(GROK))
        s.emit = AsyncMock()
        s.spend = Mock()
        frames = AsyncMock()
        monkeypatch.setattr(LiveAgent, "_frames", frames)
        await s.live_start(provider=GROK)
        try:
            a = s.live
            b = a.backend
            await asyncio.sleep(0)
            frames.assert_not_called()
            assert a.summary()["frames_sent"] == 0
            assert b.url() == "wss://api.grok.com/v1/realtime?model=grok-voice-3.0"
            assert not await b.send_frame(Frame(b"no", 32, 32, 0))
            setup = wire.outbound[0]["session"]
            assert setup["turn_detection"] == {"type": "server_vad"}
            assert setup["audio"]["input"]["transcription"] == {"model": "grok-transcribe"}
            assert "no screen images" in setup["instructions"]
            assert setup["tools"] and all(t["type"] == "function" for t in setup["tools"])
            assert len(wire.outbound) == 1
            assert any("no screen images" in c.kwargs.get("text", "") for c in s.emit.await_args_list)
            wire.queue(
                {"type": "conversation.item.input_audio_transcription.updated", "transcript": "Open"},
                {"type": "conversation.item.input_audio_transcription.updated", "transcript": "Show"},
                {"type": "conversation.item.input_audio_transcription.completed", "transcript": "Show me"},
                {"type": "response.created", "response": {"id": "r1"}},
                {"type": "response.function_call_arguments.done", "response_id": "r1", "name": "say",
                 "arguments": json.dumps({"text": "invalid"})},
                {"type": "response.function_call_arguments.done", "response_id": "r1", "call_id": "x",
                 "name": "say", "arguments": json.dumps({"text": "test"})},
                {"type": "response.output_item.done", "response_id": "r1",
                 "item": {"type": "function_call", "status": "completed", "call_id": "x", "name": "say"}},
                {"type": "response.done", "response": {"id": "r1"}},
            )
            async with asyncio.timeout(1):
                while len(wire.outbound) < 3:
                    await asyncio.sleep(0)
            captions = [c.kwargs["text"] for c in s.emit.await_args_list if c.args[0] == "live.transcript"]
            assert captions == ["Open", "Show", "Show me"]
            assert a.metrics.total_calls == 1
            assert "Missing Live tool call ID" in a.metrics.errors
            assert wire.outbound[1]["item"]["type"] == "function_call_output"
            assert b.estimated_cost(2) == 0.16
            await b.send_text("test")
            assert b.estimated_cost(2) == 0.164
            assert all("image_url" not in str(e) for e in wire.outbound)
        finally:
            await s.live_stop()
        assert wire.closed

    asyncio.run(scenario())


@pytest.mark.parametrize("suffix", ["", "-mini"])
def test_openrouter_single_route_ga_images_and_cumulative_cost(wire, suffix):
    async def scenario():
        spec = RELAY + suffix
        b = make_backend(spec, settings(spec), speak=True)
        url = urlsplit(b.url())
        assert url.netloc == "openrouter.ai" and url.path == "/api/alpha/realtime"
        query = parse_qs(url.query)
        assert query["model"] == ["openai/gpt-realtime-2.1" + suffix]
        assert json.loads(query["provider"][0]) == {
            "only": ["openai"], "order": ["openai"], "allow_fallbacks": False,
        }
        wire.queue({"type": "openrouter.session.started"}, {"type": "session.updated"})
        await b.connect("fixture", TOOLS)
        setup = wire.outbound[0]["session"]
        assert setup["type"] == "realtime" and setup["output_modalities"] == ["audio"]
        assert setup["audio"]["input"]["transcription"] == {"model": "gpt-transcribe"}
        assert await b.send_frame(Frame(b"fixture", 32, 32, 0))
        assert wire.outbound[1]["item"]["content"][0]["type"] == "input_image"
        assert b.estimated_cost(0.5) is None
        wire.queue({"type": "openrouter.session.cost", "cost_dollars": 0.17},
                   {"type": "openrouter.session.cost", "cost_dollars": "0.19"},
                   {"type": "response.output_text.delta", "delta": "ok"})
        assert (await anext(b.events())).text == "ok"
        assert b.estimated_cost(0.5) == 0.19
        for value in (None, {}, "NaN", "inf", True, -1):
            b.provider_event({"type": "openrouter.session.cost", "cost_dollars": value})
            assert b.estimated_cost(0.5) is None
        await b.close()

    asyncio.run(scenario())


def test_missing_cost_is_not_free_or_silently_removed_from_medians():
    unknown = bench_live.RunResult("live", 1, cost_usd=None, cost_per_min=None)
    measured = bench_live.RunResult("live", 2, cost_usd=0.1, cost_per_min=0.3)
    assert "cost unknown" in bench_live._progress(unknown, 1)
    assert bench_live.table([unknown, measured]).count("unknown") == 2
