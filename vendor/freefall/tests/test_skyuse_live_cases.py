"""Replayed provider events and isolated synthetic controls. No device or network access."""

import asyncio
import json
from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from freefall.capture.ring import FrameRing
from freefall.decide.base import Answer
from freefall.live import LiveAgent, LiveEvent, ProviderGrounder, Resolver, fallbacks, make_backend, match_ax
from freefall.live.agent import _draw_ref, diff_box, live_prompt
from freefall.live.fake import FakeLiveBackend
from freefall.live.interactions import GeminiInteractionsBackend
from freefall.live.openai import OpenAIRealtimeBackend
from freefall.live.qwen import QwenOmniBackend
from freefall.live.resolve import words
from freefall.providers.base import ProviderError
from freefall.types import Frame


def control(title="Open", *, x=10, y=8, role="button", **kwargs):
    return dict(title=title, x=x, y=y, w=24, h=20, role=role, **kwargs)


def frame(payload=b"first", at=0.0):
    return Frame(payload, 200, 150, at)


def fixture_agent(rows=None, *, mode="drive"):
    ring = FrameRing()
    ring.push(frame())
    query = AsyncMock(return_value=rows or [control()])
    s = SimpleNamespace(
        mode=mode,
        ring=ring,
        platform="linux",
        frame_hold=lambda f: None,
        live_turn=lambda: nullcontext(True),
        clock=SimpleNamespace(now=lambda: 1.0),
        emit=AsyncMock(),
        stop=AsyncMock(),
        live_act=AsyncMock(side_effect=lambda batch: [line + " (ok)" for line in batch]),
        live_screen_moved=AsyncMock(return_value=True),
    )
    a = LiveAgent(s, FakeLiveBackend(), Resolver(query, None, ring.newest), None)
    s.live = a
    return a


def test_vietnamese_typing_preserves_the_literal_and_needs_an_ack():
    async def scenario():
        a = fixture_agent()
        a.s.platform = "macos"
        request = "Gõ KIỂM TRA vào trang TextEdit trống này, rồi dừng."
        await a._on_event(LiveEvent("transcript_in", text=request, final=True))
        assert not a.heard_stop
        line = 'type "KIỂM TRA"'
        await a._on_event(LiveEvent("tool_call", name="act", call_id="type1", args={"lines": [line]}))
        await asyncio.gather(*a.tasks)
        await a._on_event(LiveEvent("turn_complete"))
        a.s.live_act.assert_awaited_once_with([line])
        assert a.backend.results[-1][1]["ok"]
        assert not any(c.args[0] == "say" for c in a.s.emit.await_args_list)
        a.s.live_act = AsyncMock(return_value=[])
        result = await a.tool_act([line])
        assert result["ok"] is False
        await a._on_event(LiveEvent("transcript_in", text="Dừng lại!", final=True))
        assert a.heard_stop
        assert (await a.tool_act([line]))["ok"] is False
        a.s.live_act.assert_awaited_once()

    asyncio.run(scenario())


def test_completed_empty_live_turn_notifies_once_without_retrying_or_echoing():
    async def scenario():
        a = fixture_agent()
        await a._on_event(LiveEvent("transcript_in", text="Gõ KIỂM TRA", final=True))
        await a._on_event(LiveEvent("turn_complete"))
        await a._on_event(LiveEvent("turn_complete"))
        replies = [c.kwargs["text"] for c in a.s.emit.await_args_list if c.args[0] == "say"]
        assert len(replies) == 1 and "KIỂM" not in replies[0]
        a.s.live_act.assert_not_called()
        await a._on_event(LiveEvent("transcript_in", text="Stop", final=True))
        await a._on_event(LiveEvent("turn_complete"))
        assert len([c for c in a.s.emit.await_args_list if c.args[0] == "say"]) == 1

    asyncio.run(scenario())


def test_native_labels_numbers_ordinals_missing_geometry_and_unicode():
    rows = [control("Schließen"), control("Close", x=44), control("关闭", x=78), control("हटाएं", x=112)]
    assert words("this") == ["this"]
    for row in rows:
        assert match_ax(row["title"] + " button", rows)[0] is row
    assert match_ax("Close dialog", rows) is None
    assert match_ax("Clo", rows) is None
    assert match_ax("report 3", [control("report 13"), control("report")]) is None
    reports = [control(f"Report {index}", y=index * 25) for index in range(1, 11)]
    assert match_ax("8th report", reports)[0] is reports[7]
    invalid = [None, [], {"x": 1}, control(x=float("nan")), control(x=-50), control(role=[]), control(enabled=False)]
    assert match_ax("Open", invalid + [control()])[0] == control()


def test_resolver_never_acts_on_a_tie_but_collapses_identical_physical_controls():
    async def run():
        query = AsyncMock(return_value=[control(), control(x=60)])
        resolver = Resolver(query, None, frame)
        assert await resolver.find("Open", wait_s=0) is None
        query.return_value = [control(), control(), control(x=500)]
        assert (await resolver.find("Open", wait_s=0)).x == 22
        query.return_value = [control("Version"), control("Version", x=80, layer="popover")]
        assert (await resolver.find("Version", wait_s=0)).x == 92
        n = query.await_count
        assert await resolver.find("   ") is None and query.await_count == n

    asyncio.run(run())


def test_matching_grounder_rejects_stale_frames():
    async def run():
        frames = [frame()]

        async def locate(target, original):
            frames.append(frame(b"changed", at=1))
            return (20, 30)

        g = SimpleNamespace(locate=locate, name="fixture")
        resolver = Resolver(None, g, lambda: frames[-1])
        assert await resolver.find("Open") is None
        assert resolver.stats["miss"] == 1

    asyncio.run(run())


@pytest.mark.parametrize(
    "answer",
    [
        "move 1 1",
        "scroll 1 1 0 5",
        "click 1 1 right",
        "click 1 1 x2",
        "click 1 1\nclick 2 2",
        "click 999 2",
        "drag 1 1 2 2",
    ],
)
def test_only_one_primary_click_can_ground_a_point(answer):
    async def stream(*args, **kwargs):
        yield answer

    g = ProviderGrounder.__new__(ProviderGrounder)
    g.provider = SimpleNamespace(stream=stream, coordinate_space="pixels")
    g.calls = g.input_tokens = g.output_tokens = 0
    assert asyncio.run(g.locate("Open", frame())) is None


def test_chooser_rejects_ties_and_rechecks_selected_identity_and_position():
    async def run():
        async def choose(questions):
            option, none = questions[0].options
            assert "sensitive value" not in option
            return [Answer("target", "choice", choice=option, probabilities={option: confidence, none: 1 - confidence})]

        row = control("Look up", id="a", value="sensitive value")
        query = AsyncMock(return_value=[row])
        r = Resolver(query, None, frame, chooser=SimpleNamespace(decide=choose))
        confidence = 0.5
        assert await r.find("Search", wait_s=0) is None
        confidence = 0.95
        query.side_effect = [[row], [dict(row, id="b")], [row], [dict(row, x=79)]]
        assert await r.find("Search", wait_s=0) is None
        assert (await r.find("Search", wait_s=0)).x == 91

    asyncio.run(run())


def test_live_prompt_uses_client_shortcuts_and_scoped_open():
    for platform, modifier in (("macos", "cmd"), ("windows", "ctrl"), ("linux", "ctrl")):
        system = live_prompt(platform)
        assert f"press {modifier}+a" in system
        assert 'open "App name"' in system and "scroll down" in system
    assert 'open "App name"' not in live_prompt("linux", private=True)
    assert 'open "App name"' not in live_prompt("windows", mode="guide")


def test_single_digit_and_equal_luminance_color_changes_survive_the_frame_gate():
    before = Image.new("RGB", (1920, 1080), (255, 0, 0))
    after = before.copy()
    after.putpixel((118, 76), (0, 130, 0))
    fraction, box = diff_box(before, after)
    assert 0 < fraction < 0.00001
    assert box == (118, 76, 119, 77)
    assert diff_box(before, before)[1] is None


def test_reference_moves_with_the_same_control_and_rejects_replacement():
    async def run():
        a = fixture_agent([control(id="original")])
        ref = (await a.tool_find("Open"))["ref"]
        a.resolver.ax_query.return_value = [control(id="original", x=50)]
        assert await a._resolve_line(f"click @{ref}") == ("click 62 18", None)
        a.resolver.ax_query.return_value = [control(id="replacement", x=50)]
        rejected = await a.tool_act([f"click @{ref}"])
        assert not rejected["ok"] and not rejected["done"]
        assert not (await a.tool_act(["click 62 18"]))["ok"]
        a.s.live_act.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("bad", [None, 42, False, {}, "press enter\npress tab", "not_a_command", "   "])
def test_malformed_batch_never_runs_its_prefix(bad):
    a = fixture_agent()
    out = asyncio.run(a.tool_act(["press tab", bad]))
    assert not out["ok"] and out["done"] == []
    a.s.live_act.assert_not_awaited()


def test_draw_ids_text_and_partial_results():
    async def run():
        assert _draw_ref("erase @t1") is None
        assert _draw_ref('label 12 23 "use @t1"') is None
        assert _draw_ref('arrow 12 23 @"Open"') is not None
        a = fixture_agent()
        assert (await a.tool_draw(['label 12 23 "error @t1"']))["ok"]
        a.s.live_act.side_effect = lambda _: ["box 1 1 12 12 (ok)"]
        out = await a.tool_draw(["box 1 1 12 12", "box 22 22 12 12"])
        assert not out["ok"]
        a.resolver.ax_query.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("moved", [True, False, None])
def test_page_scroll_requires_visible_movement_and_never_anchors_to_tab(moved):
    async def run():
        a = fixture_agent([control("Results", role="tab")])
        a.s.live_screen_moved.return_value = moved
        out = await a.tool_act(["scroll down"])
        a.s.live_act.assert_awaited_once_with(["scroll 100 75 0 600"])
        assert out["ok"] is (moved is True)
        assert await a._resolve_line('scroll @"Results" 0 600') == ("scroll 100 75 0 600", None)
        assert await a._resolve_line("scroll up") == ("scroll 100 75 0 -600", None)
        a.s.live_act.side_effect = lambda _: ["denied: fixture"]
        assert not (await a.tool_act(["scroll down"]))["ok"]
        a.s.live_screen_moved.assert_awaited_once()

    asyncio.run(run())


def test_expected_click_verifies_fresh_evidence_and_never_repeats_an_uncertain_action():
    async def run():
        a = fixture_agent()
        results = iter([0.03, 0.5, 0.97])

        async def decide(questions, *, images):
            assert questions[0].instructions == "Result visible"
            assert images[0] is a.s.ring.newest()
            return [Answer("check", "predicate", probability=next(results))]

        async def submit(lines):
            a.s.ring.push(frame(b"result", 2))
            return [lines[0] + " (ok)"]

        a.s.live_act.side_effect = submit
        a.decider = SimpleNamespace(decide=decide)
        first = await a.tool_act(['click @"Open"'], expected="Result visible")
        assert not first["ok"] and first["ran"] and not first["verified"]
        assert not (await a.tool_act(['click @"Open"']))["ok"]
        a.s.live_act.assert_awaited_once()
        assert (await a.tool_check())["verified"]

    asyncio.run(run())


def test_held_or_stale_screen_is_never_used_for_a_measurement():
    async def run():
        a = fixture_agent()
        a.decider = SimpleNamespace(decide=AsyncMock())
        a.last_act_t = 3.0
        a.s.ring.wait_for = AsyncMock(return_value=None)
        assert not (await a.tool_check("ready?"))["ok"]
        a.s.frame_hold = lambda _: ("paused", 1.0)
        assert not (await a.tool_check())["ok"]
        assert not (await a.tool_find("open"))["ok"]
        assert not (await a.tool_act(["press tab"]))["ok"]
        a.decider.decide.assert_not_awaited()
        a.resolver.ax_query.assert_not_awaited()
        a.s.live_act.assert_not_awaited()

    asyncio.run(run())


def test_malformed_audio_packet_stops_instead_of_truncating_the_request():
    async def run():
        a = fixture_agent()
        a.s.live_stop = AsyncMock()
        a.feed_audio(b"!")
        await asyncio.sleep(0)
        assert a.heard_stop and a.audio_q.empty()
        a.s.live_stop.assert_awaited_once()
        assert not (await a.tool_act(["press tab"]))["ok"]
        a.s.live_act.assert_not_awaited()

    asyncio.run(run())


def test_stop_blocks_tools_on_ordinary_realtime_as_well_as_duplex():
    async def run():
        a = fixture_agent()
        await a._on_event(LiveEvent("transcript_in", text="SkyUse, stopp", final=True))
        a.s.stop.assert_awaited_once()
        await a._on_event(LiveEvent("tool_call", name="act", call_id="late", args={"lines": ["press tab"]}))
        assert not a.backend.results[-1][1]["ok"] and a.heard_stop
        a.s.live_act.assert_not_awaited()

    asyncio.run(run())


def test_replay_history_is_bounded_and_preserves_totals():
    async def run():
        a = fixture_agent()
        for i in range(550):
            await a._tool(LiveEvent("tool_call", name="say", call_id=str(i), args={"text": "test"}))
        assert len(a.trace) <= 512 and len(a.metrics.tool_calls) <= 512
        assert len(a._answered) == 64 and a.summary()["tool_calls"] == 550

    asyncio.run(run())


def test_duplex_setup_preserves_events_after_handshake_and_json_step_arguments():
    async def run():
        b = GeminiInteractionsBackend(api_key="fixture")
        record = {
            "event_type": "step.start",
            "step": {"type": "function_call", "name": "say", "call_id": "id", "arguments": '{"text":"done"}'},
        }
        stream = [{"event_type": "interaction.created", "interaction_id": "one"}, record]
        b._ws = SimpleNamespace(recv=AsyncMock(return_value=json.dumps({"events": stream})))
        await b._await_created()
        assert b.interaction_id == "one"
        assert await anext(b.events()) == LiveEvent("tool_call", name="say", call_id="id", args={"text": "done"})
        record["step"]["arguments"] = "[1]"
        assert b._map(record, {})[0].kind == "error"
        assert b._map({"event_type": "output.audio.append", "data": "!"}, {})[0].kind == "error"

    asyncio.run(run())


def test_duplex_reconnection_is_for_the_same_interaction_only():
    async def run():
        b = GeminiInteractionsBackend(api_key="fixture")
        b._pending = [{"event_type": "interaction.requires_reconnection"}]
        b._ws = SimpleNamespace(recv=AsyncMock(return_value=json.dumps({"event_type": "interaction.completed"})))
        b._reconnect = AsyncMock(return_value=True)
        assert [x.kind async for x in b.events()] == ["closed"]
        b._reconnect.assert_awaited_once()
        b.interaction_id = "one"
        b._ws.recv.return_value = json.dumps({"event_type": "interaction.connected", "interaction_id": "two"})
        with pytest.raises(ProviderError, match="different interaction"):
            await b._await_created()
        assert b.interaction_id == "one"

    asyncio.run(run())


def websocket(*messages):
    queue = [json.dumps(msg) if not isinstance(msg, str) else msg for msg in messages]
    return SimpleNamespace(send=AsyncMock(), recv=AsyncMock(side_effect=queue))


def test_overlapping_tool_results_issue_only_one_deferred_create():
    async def run():
        b = OpenAIRealtimeBackend(api_key="fixture")
        b._ws = websocket(
            {"type": "response.created", "response": {"id": "r1"}},
            {"type": "response.done", "response": {"id": "r1", "status": "completed"}},
        )
        await asyncio.gather(b.send_text("go"), b.send_tool_result("a", "act", {}), b.send_tool_result("b", "say", {}))
        types = lambda: [json.loads(c.args[0])["type"] for c in b._ws.send.await_args_list]  # noqa: E731
        assert types().count("response.create") == 1 and types().count("conversation.item.create") == 3
        assert (await anext(b.events())).kind == "turn_complete"
        assert types().count("response.create") == 2 and types()[-1] == "response.create"

    asyncio.run(run())


def test_stale_captions_and_late_cancellations_do_not_interrupt_a_new_turn():
    async def run():
        b = OpenAIRealtimeBackend(api_key="fixture")
        b._ws = websocket(
            {"type": "input_audio_buffer.speech_started", "item_id": "a"},
            {"type": "input_audio_buffer.speech_started", "item_id": "b"},
            {"type": "conversation.item.input_audio_transcription.completed", "item_id": "a", "transcript": "old"},
            {"type": "conversation.item.input_audio_transcription.completed", "item_id": "b", "transcript": "new"},
            {"type": "response.created", "response": {"id": "r1"}},
            {"type": "response.created", "response": {"id": "r2"}},
            {"type": "response.done", "response": {"id": "r1", "status": "cancelled"}},
            {"type": "response.output_text.delta", "delta": "old", "response_id": "r1"},
            {"type": "response.output_text.delta", "delta": "new", "response_id": "r2"},
            {"type": "response.done", "response": {"id": "r2", "status": "completed"}},
        )
        events = b.events()
        seen = [await anext(events) for _ in range(5)]
        assert [(e.kind, e.text) for e in seen] == [
            ("activity", ""),
            ("activity", ""),
            ("transcript_in", "new"),
            ("transcript_out", "new"),
            ("turn_complete", ""),
        ]

    asyncio.run(run())


def test_invalid_packets_never_become_commands_and_qwen_text_alias_is_supported():
    async def run():
        b = QwenOmniBackend(api_key="fixture")
        b._ws = websocket(
            "not JSON",
            [],
            {"type": "response.function_call_arguments.done", "name": "act", "arguments": "[1]"},
            {"type": "response.text.delta", "delta": "answer"},
        )
        events = b.events()
        assert [(await anext(events)).kind for _ in range(3)] == ["error"] * 3
        assert await anext(events) == LiveEvent("transcript_out", text="answer")

    asyncio.run(run())


def test_qwen_image_gate_uses_authenticated_audio_order_and_original_geometry(monkeypatch):
    async def run():
        import freefall.live.qwen as qwen

        b = QwenOmniBackend(api_key="fixture")
        b._ws = websocket()
        original = Image.new("RGB", (200, 150), (100, 120, 110))
        buf = BytesIO()
        original.save(buf, "JPEG")
        f = frame(buf.getvalue())
        assert not await b.send_frame(f)
        b._audio_started = True  # fixture state only, no microphone or generated signal
        monkeypatch.setattr(qwen, "MAX_JPEG_BYTES", len(f.jpeg) - 1)
        assert await b.send_frame(f)
        assert not await b.send_frame(f)
        assert b.frames_sent == 1 and b.max_fps == b.burst_fps == 1
        assert b._ws.send.await_count == 1

    asyncio.run(run())


def test_factory_explicit_voice_settings_and_scoped_fallbacks():
    cfg = SimpleNamespace(api_key=Mock(return_value="fixture"), base_url=Mock(return_value="http://127.0.0.1:8000/v1"))
    for vendor in ("openai-realtime", "qwen-realtime"):
        backend = make_backend(vendor + ":m x", cfg, speak=True, silence_ms=320)
        assert backend.speak and backend.silence_ms == 320
        assert backend.url() == "ws://127.0.0.1:8000/v1/realtime?model=m+x"
    assert make_backend("gemini-live", cfg, speak=False).model == "gemini-live-1"
    assert make_backend("gemini-duplex", cfg, speak=False, silence_ms=320).model == "gemini-live-duplex-1"
    assert fallbacks("gemini:models/gemini-live-1") == fallbacks("gemini-live") == ("gemini-live:gemini-4-live",)
    assert fallbacks("gemini-duplex:models/gemini-live-duplex-1") == fallbacks("gemini-duplex")
    assert fallbacks("openai:gemini-live-1") == ()
