"""Replay existing fixtures or labelled packet tokens. No recording, socket or playback."""

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from freefall.audio import sources, vad
from freefall.live import agent
from freefall.live.audio_gate import AudioGate, RATE
from freefall.live.base import resample_pcm16
from freefall.live.fake import FakeLiveBackend
from freefall.live.gemini import GeminiLiveBackend


@pytest.fixture
def packet(monkeypatch):
    # Uninterpreted token bytes. Only the labels determine the VAD readings.
    monkeypatch.setattr(vad, "rms_dbfs", lambda x: -18 if x.startswith(b"V") else -120)
    monkeypatch.setattr(agent, "voiced", lambda x: x.startswith(b"V"))
    return lambda label, ms: label * (ms * RATE * 2 // 1000)


def stream(backend, *packets):
    session = SimpleNamespace(clock=SimpleNamespace(now=lambda: 1), live_stop=AsyncMock())
    live = session.live = agent.LiveAgent(session, backend, SimpleNamespace(stats={}), None)

    async def pump():
        for item in packets:
            live.feed_audio(item)
        live.audio_q.put_nowait(None)
        await live._audio()

    asyncio.run(pump())
    return live


def test_long_idle_short_pause_two_turns_and_exact_wire_order(packet):
    gate = AudioGate(SimpleNamespace(silence_ms=300))
    assert not list(gate.feed(packet(b"A", 5000)))
    first = packet(b"V", 40) + packet(b"B", 470) + packet(b"V", 80)
    assert not gate._open
    before = list(gate.feed(first))
    assert not any(end for _, end in before)
    after = list(gate.feed(packet(b"C", 800) + packet(b"V", 20) + packet(b"D", 550)))
    assert sum(end for _, end in after) == 2
    assert b"".join(chunk for chunk, _ in before + after) == (
        packet(b"A", 200) + first + packet(b"C", 500)
        + packet(b"C", 200) + packet(b"V", 20) + packet(b"D", 500)
    )


def test_very_long_speech_neither_buffers_nor_forces_a_turn_end(packet):
    gate = AudioGate(SimpleNamespace(silence_ms=850))
    speech = packet(b"V", 21_000)
    output = list(gate.feed(speech))
    assert not any(end for _, end in output)
    assert b"".join(chunk for chunk, _ in output) == speech
    assert not gate.vad.utterance() and not gate.vad._pre
    assert not any(end for _, end in gate.feed(packet(b"A", 960)))
    assert list(gate.feed(packet(b"B", 800))) == [(packet(b"B", 10), True)]


@pytest.mark.parametrize("opts", [
    {}, {"silence_ms": None}, {"silence_ms": -1},
    {"silence_ms": 250, "full_duplex": True},
])
def test_unknown_or_duplex_stream_is_unchanged(packet, opts):
    burst = packet(b"A", 600)
    assert list(AudioGate(SimpleNamespace(**opts)).feed(burst)) == [(burst, False)]


def test_live_pump_reports_sent_time_and_flushes_gemini_once(monkeypatch, packet):
    monkeypatch.setattr("freefall.live.gemini.resample_pcm16", lambda x, *_: x)
    backend = GeminiLiveBackend("model", api_key="fixture")
    backend.session = SimpleNamespace(send_audio=AsyncMock(), send_audio_end=AsyncMock())
    live = stream(backend, packet(b"A", 700), packet(b"V", 100), packet(b"B", 1000))
    summary = live.summary()
    assert summary["audio_s"] == 1.8
    assert summary["audio_sent_s"] == 0.8
    backend.session.send_audio_end.assert_awaited_once()
    assert b"".join(c.args[0] for c in backend.session.send_audio.await_args_list) == (
        packet(b"A", 200) + packet(b"V", 100) + packet(b"B", 500)
    )


def test_end_marker_failure_stops_before_following_request(packet):
    backend = FakeLiveBackend(script=[])
    backend.send_audio = AsyncMock()
    backend.send_audio_end = AsyncMock(side_effect=RuntimeError("test"))
    live = stream(backend, packet(b"V", 100), packet(b"A", 800), packet(b"V", 40))
    live.s.live_stop.assert_awaited_once()
    assert live.summary()["audio_sent_s"] == 0.6
    assert live.summary()["errors"] == ["audio: RuntimeError"]


def test_interrupted_stream_never_commits_partial_request(packet):
    backend = FakeLiveBackend(script=[])
    backend.send_audio_end = AsyncMock()
    session = SimpleNamespace(clock=SimpleNamespace(now=lambda: 1))
    live = session.live = agent.LiveAgent(session, backend, SimpleNamespace(stats={}), None)

    async def interrupted(data, rate):
        if data.startswith(b"A"):
            live._audio_interrupted = True

    backend.send_audio = AsyncMock(side_effect=interrupted)

    async def pump():
        live.feed_audio(packet(b"V", 100) + packet(b"A", 600))
        live.audio_q.put_nowait(None)
        await live._audio()

    asyncio.run(pump())
    backend.send_audio_end.assert_not_awaited()
    assert backend.send_audio.await_count == 2


@pytest.mark.parametrize("name", ["en_stop", "fr_stop", "ar_stop"])
def test_existing_short_stop_recording_reaches_server_vad(name):
    folder = os.getenv("FREEFALL_TEST_VOICE")
    root = Path(folder) if folder else Path(__file__).parent / "fixtures" / "voice"
    if not folder and not (root / "silence.wav").is_file():
        pytest.skip("Optional recordings are not part of the SkyUse package")

    def replay(stem):
        pcm, rate = sources.read_wav(root / f"{stem}.wav")
        return resample_pcm16(pcm, rate, RATE)

    silence = replay("silence")
    original = replay(name)
    backend = FakeLiveBackend(script=[])
    backend.send_audio = AsyncMock(wraps=backend.send_audio)
    live = stream(backend, silence[:RATE], original, silence[:RATE * 2])
    assert not live.metrics.errors
    assert backend._utterance == 1 and not backend._speaking
    sent = b"".join(call.args[0] for call in backend.send_audio.await_args_list)
    assert original in sent
    assert 0 < live.metrics.audio_sent_s < live.metrics.audio_s
