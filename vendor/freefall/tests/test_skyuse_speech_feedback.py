"""Separate speech recognition, planning and confirmation without opening devices."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from brain_host import as_brain_host
from freefall.cli import cmd_replay
from freefall.config import Config
from freefall.providers.fake import FakeProvider
from freefall.server.session import Session
from test_server import DELETE, client, send, until


@pytest.mark.parametrize("early_hit", [True, False])
def test_recognition_detail_is_transient_and_timing_has_no_content(monkeypatch, early_hit):
    async def run():
        session = Session(Config())
        session.telemetry = Mock()
        emit = session.emit = AsyncMock()
        session.clock = SimpleNamespace(now=lambda: 4.0)
        early = SimpleNamespace(
            take=AsyncMock(return_value="Demo" if early_hit else None), stats=SimpleNamespace(wait_ms=12.0)
        )
        session.transcribe = AsyncMock(return_value="Demo")
        monkeypatch.setattr("freefall.server.session.heard_speech", lambda *_: True)

        async def submit(text, user):
            assert user and text == "Demo"
            assert (session.status, session.status_detail) == ("Thinking", "Transcribing")
            await session.label("Thinking")

        session.start_request = submit
        try:
            await session.listen(b"", early)
            assert [call.kwargs for call in emit.await_args_list] == [
                {"label": "Thinking", "detail": "Transcribing"}, {"label": "Thinking"},
            ]
            if early_hit:
                session.transcribe.assert_not_called()
                session.telemetry.event.assert_called_once_with("stt_early", wait_ms=12.0)
            else:
                session.telemetry.event.assert_called_once_with("stt_wait", wait_ms=0.0)
        finally:
            await session.close()

    asyncio.run(run())


@pytest.mark.parametrize("busy", [True, False])
def test_empty_request_restores_idle_without_masking_an_active_confirmation(busy):
    async def run():
        session = Session(Config())
        session.emit = AsyncMock()
        try:
            if busy:
                await session.label("Waiting for you")
            await session.listen(b"")
            assert session.status == ("Waiting for you" if busy else "Listening")
            assert session.status_detail is None
            labels = [call.kwargs["label"] for call in session.emit.await_args_list if "label" in call.kwargs]
            assert labels == (["Waiting for you"] if busy else ["Thinking", "Listening"])
        finally:
            await session.close()

    asyncio.run(run())


def test_replay_shows_only_measured_numeric_waits_and_preserves_zero(tmp_path, capsys):
    records = [
        {"type": "stt_early", "wait_ms": 0.0}, {"type": "stt_wait", "wait_ms": 40.2},
        {"type": "turn_done", "ttft_ms": 80.4}, {"type": "turn_done"},
        {"type": "turn_done", "ttft_ms": True}, {"type": "stt_wait", "wait_ms": "invalid"},
    ]
    path = tmp_path / "events.jsonl"
    path.write_text("".join(json.dumps({"t": i, **row}) + "\n" for i, row in enumerate(records)), encoding="utf-8")
    assert cmd_replay(SimpleNamespace(run=path)) == 0
    lines = [line.strip() for line in capsys.readouterr().out.splitlines() if " ms" in line]
    assert lines == [
        "Transcription wait after release: 0.0 ms",
        "Transcription wait after release: 40.2 ms",
        "Planner time to first token: 80.4 ms",
    ]


@pytest.mark.parametrize("approved", [None, False])
def test_expired_confirmation_and_explicit_no_are_distinct_and_neither_posts(monkeypatch, approved):
    as_brain_host(monkeypatch, "macos")
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: FakeProvider(script=[DELETE + "\n"]))
    monkeypatch.setenv("OPENROUTER_API_KEY", "isolated-test-only")

    async def run():
        async with client("background") as (ws, session):
            session.cfg.provider = "openrouter:test/planner"
            session.request = AsyncMock(return_value=approved)
            await send(ws, "input.text.append", text="Review the sample")
            event = await until(ws, "error", code="stopped")
            assert ("Confirmation expired" in event["message"]) == (approved is None)
            session.request.assert_awaited_once()
            assert session.request.await_args.args[1] == "confirm.request"
            assert session.sent_cmd_id is None

    asyncio.run(run())
