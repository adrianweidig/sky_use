"""Offline regressions for voice. No microphone, playback, model files or real endpoint.

FREEFALL_TEST_VOICE may point at an existing read-only upstream voice fixture
directory. SkyUse's small distribution intentionally omits the recordings.
"""

import asyncio
import hashlib
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from freefall.audio import early, local_speech, sources, stt, utterance, vad, voice
from freefall.audio.vocab import canonical_spelling, normalize_words
from freefall.config import Config
from freefall.decide.base import Answer


@pytest.fixture
def recording():
    root = os.getenv("FREEFALL_TEST_VOICE")
    folder = Path(root) if root else Path(__file__).parent / "fixtures" / "voice"
    if not root and not (folder / "en_open_type.wav").is_file():
        pytest.skip("Optional recordings are not part of the SkyUse package")
    return sources.read_wav(folder / "en_open_type.wav")


def test_vocabulary_is_explicit_local_only_and_preserves_literal_paths():
    words = normalize_words(["SkyUse", "sKyUse", "Blue Sky", "C++", "Déjà"])
    assert words == ("SkyUse", "Blue Sky", "C++", "Déjà")
    text = "open skyuse, blue sky and c++; keep /skyuse/a, skyuse.py, AskSkyUse and SKYUSE_1"
    assert canonical_spelling(text, words) == (
        "open SkyUse, Blue Sky and C++; keep /skyuse/a, skyuse.py, AskSkyUse and SKYUSE_1"
    )
    assert canonical_spelling("C+ sky user or skip Jeff", words) == "C+ sky user or skip Jeff"
    assert canonical_spelling("c++ c++17, skyuse.", words) == "C++ c++17, SkyUse."
    cfg = Config(stt_custom_words=["SkyUse"])
    assert stt.make_stt("whisper:small", cfg).custom_words == ("SkyUse",)
    assert "prompt" not in stt.make_stt("openai-compatible:example", cfg).form()
    assert "SkyUse" not in stt.make_stt("gemini:example", cfg).prompt


@pytest.mark.parametrize("value", ["not a list", [""], ["a\nb"], ["x" * 65], ["a"] * 65, ["z" * 64] * 17, [2]])
def test_invalid_vocabulary_is_rejected_without_echo(value):
    with pytest.raises(ValueError, match="stt_custom_words") as error:
        normalize_words(value)
    assert repr(value) not in str(error.value)


def test_whisper_prompt_reaches_only_verified_loopback_and_never_request_diagnostics(monkeypatch):
    seen = []

    def handler(request):
        seen.append((str(request.url), request.content))
        return httpx.Response(200, json={"text": "open skyuse"})

    with pytest.raises(stt.LocalURLError):
        stt.LocalWhisper("test", "https://example.invalid", custom_words=["SkyUse"])
    local = stt.LocalWhisper("test", "http://[::1]:8178/v1/?key=omit#fragment", custom_words=["SkyUse"])
    monkeypatch.setattr(local, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(stt, "pcm_to_wav", lambda *_: b"")
    assert asyncio.run(local.transcribe(b"", 16000)) == "open SkyUse"
    assert seen[0][0] == "http://[::1]:8178/v1/audio/transcriptions"
    assert b"SkyUse" in seen[0][1] and "SkyUse" not in str(local.last_request)


def test_local_vocabulary_preserves_distinct_names_on_device(monkeypatch):
    monkeypatch.setattr(local_speech, "_run", lambda *args: "open skyuse with Jeff")
    rec = stt.make_stt("parakeet:v3", Config(stt_custom_words=["SkyUse", "Jev"]))
    assert asyncio.run(rec.transcribe(b"", 16000)) == "open SkyUse with Jeff"


@pytest.mark.parametrize(
    "model,level,headroom", [("gemini-3.5-flash-lite", "minimal", False), ("gemini-4-flash", "low", True)]
)
def test_speech_budget_reuses_planner_rules_without_merging_candidates(monkeypatch, model, level, headroom):
    data = {
        "candidates": [
            {"content": {"parts": [{"thought": True, "text": "hidden"}, {"text": "open"}, {"text": " notes"}]}},
            {"content": {"parts": [{"text": "alternative"}]}},
        ]
    }
    post = AsyncMock(return_value=httpx.Response(200, json=data))
    monkeypatch.setattr(stt, "client", lambda _: SimpleNamespace(post=post))
    monkeypatch.setattr(stt, "pcm_to_wav", lambda *_: b"")
    rec = stt.GeminiTranscription(model, "fixture", "https://example.invalid")
    assert asyncio.run(rec.transcribe(b"", 16000)) == "open notes"
    generation = post.call_args.kwargs["json"]["generationConfig"]
    assert generation["thinkingConfig"] == {"thinkingLevel": level}
    assert (generation["maxOutputTokens"] > 256) == headroom


@pytest.mark.parametrize(
    "result",
    [None, {"content": {"parts": [{"text": 2}]}}, {"finishReason": "MAX_TOKENS"}, {"finishReason": "SAFETY"}],
)
def test_malformed_or_partial_transcripts_are_not_silence_or_commands(monkeypatch, result):
    response = httpx.Response(200, json={"candidates": [result]})
    monkeypatch.setattr(stt, "client", lambda _: SimpleNamespace(post=AsyncMock(return_value=response)))
    monkeypatch.setattr(stt, "pcm_to_wav", lambda *_: b"")
    with pytest.raises(RuntimeError, match="Gemini"):
        asyncio.run(stt.GeminiTranscription("test", "fixture", "https://example.invalid").transcribe(b"", 16000))
    with pytest.raises(RuntimeError, match="unreadable"):
        stt._transcript(response)


def test_language_specific_stop_words_are_whole_utterances_only():
    for stop in (
        "ＳＴＯＰ！",
        "st\u200bop",
        "stop, stop, stop, stop",
        "no, stop!",
        "wait, stop",
        "warte, stopp",
        "SkyUse, bitte abbrechen",
        "停止停止",
        "停停停",
        "ストップストップ",
        "थांबा",
        "لغو کن",
        "توقف",
        "থামাও",
        "durdur",
        "請停一下",
        "přestaň",
    ):
        assert utterance.is_stop(stop), stop
    for task in ("stop the timer", "type stop", "no pare", "不要停止", "停止播放", "wait for the stop", "open notes"):
        assert not utterance.is_stop(task), task
    for text in ("type [music].wav", "open report (2024).pdf", "write a*b*c", "multiply 3**2", "type (audio settings)"):
        assert utterance.clean_transcript(text) == text
    assert utterance.clean_transcript("[BLANK_AUDIO] hello (upbeat music)") == "hello"


def test_cannot_start_a_partial_after_a_missing_or_malformed_decision():
    full = Answer("addressed_to_agent", "predicate", probability=0.93)
    for answers in (
        [full],
        [full, full],
        [full, Answer("intent_complete", "predicate", probability=float("nan"))],
        [full, Answer("intent_complete", "predicate", probability=2)],
    ):
        pipe = voice.VoicePipeline(stt.FakeSTT(), SimpleNamespace(decide=AsyncMock(return_value=answers)))
        probability, _ = asyncio.run(pipe._addressed("open notes", partial=True))
        assert probability is None


def test_mandarin_negation_waits_for_the_complete_request():
    assert voice.make_voice_vad(16000, "zh-CN").hangover_ms == 600
    assert voice.make_voice_vad(16000, "en").hangover_ms == 500
    assert voice.VoicePipeline(stt.make_stt("whisper:small", Config(stt_language="zh")), None).final_only
    assert not voice.VoicePipeline(stt.FakeSTT(), None).final_only


def test_completed_failure_is_collected_before_another_early_run():
    async def run():
        earlier = Mock()
        earlier.done.return_value = True
        earlier.cancelled.return_value = False
        recognizer = SimpleNamespace(transcribe=AsyncMock(return_value="complete"))
        watcher = early.EarlyTranscriber(recognizer, 16000, _task=earlier)
        watcher._start(b"")
        earlier.exception.assert_called_once()
        assert await watcher.take() == "complete"
        assert early.EarlyTranscriber(stt.GeminiTranscription("test", None, ""), 16000)._single_run
        assert not early.EarlyTranscriber(stt.LocalWhisper("test", "http://127.0.0.1"), 16000)._single_run

    asyncio.run(run())


def test_mic_interruption_closes_stream_without_yielding_an_incomplete_command(monkeypatch):
    closed = []

    class Interrupted:
        def __init__(self, *, callback, **_):
            self.callback = callback

        def __enter__(self):
            self.callback(b"", 0, None, "overflow")

        def __exit__(self, *_):
            closed.append(True)

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=Interrupted))

    async def run():
        with pytest.raises(RuntimeError, match="interrupted"):
            await anext(sources.mic_chunks())

    asyncio.run(run())
    assert closed == [True]


def test_wav_validation_precedes_overwrite_and_rejects_bad_headers(tmp_path):
    path = tmp_path / "keep.wav"
    path.write_text("invalid header")
    for rate in (0, -1, 2**31):
        with pytest.raises(ValueError):
            sources.write_wav(path, b"", rate)
    assert path.read_text() == "invalid header"
    with pytest.raises(ValueError, match="invalid or truncated"):
        sources.read_wav(path)
    with pytest.raises(ValueError, match="whole samples"):
        sources.resample(b"!", 16000, 16000)


def test_vad_short_noise_and_flush_do_not_leave_a_partial_start(recording, monkeypatch):
    pcm, rate = recording
    gate = vad.EnergyVAD(rate)
    block = pcm[: rate * 60 // 1000]
    monkeypatch.setattr(vad, "rms_dbfs", lambda _: -10.0)
    assert gate.feed(block) == gate.feed(block) == []
    assert gate.flush() == []
    assert gate.feed(block) == gate.feed(block) == []
    assert [ev.kind for ev in gate.feed(block)] == ["start"]
    assert gate.flush()[0].kind == "end"
    mixed = iter([-60.0, -10.0, -10.0] * 40)
    monkeypatch.setattr(vad, "rms_dbfs", lambda _: next(mixed))
    for _ in range(40):
        assert not gate.feed(block)
    assert len(gate._pre) <= 10


def test_long_whisper_metadata_preserves_every_original_sample(recording, monkeypatch):
    from freefall.audio import utterance

    pcm, _ = recording
    # Exercise segmentation by shortening the declared input clock. Only
    # existing samples are sliced, never played, synthesized or written.
    monkeypatch.setattr(utterance, "heard_speech", lambda *_: True)
    pieces = list(local_speech.whisper_pieces(pcm, 1000))
    assert len(pieces) > 1 and all(0 < len(piece) <= 60000 for piece in pieces)
    assert b"".join(pieces) == pcm


def test_loopback_on_device_worker_skips_cancelled_request(monkeypatch):
    cancel = threading.Event()
    cancel.set()
    monkeypatch.setattr(local_speech, "problem", lambda *_: pytest.fail("worker loaded a model"))
    assert local_speech._run("whisper:small", b"", cancelled=cancel) == ""


def test_linux_locale_and_override(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("FREEFALL_SPEECH_LANGUAGE", raising=False)
    monkeypatch.delenv("LANGUAGE", raising=False)
    monkeypatch.setenv("LC_ALL", "es.UTF-8")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert local_speech.language(("en", "es", "de")) == "es"
    monkeypatch.setenv("FREEFALL_SPEECH_LANGUAGE", "de-DE")
    assert local_speech.language(("en", "es", "de")) == "de"


def test_existing_verified_fixture_is_never_rewritten_or_sent_online(monkeypatch, tmp_path):
    payload = b"fixture file"
    files = {"fixture.txt": ("fixture.txt", len(payload), hashlib.sha256(payload).hexdigest())}
    fake = local_speech.LocalModel("local-test", "example/fixture", "abc", files, "unused", "none")
    monkeypatch.setitem(local_speech.MODELS, "test", fake)
    monkeypatch.setenv("FREEFALL_MODELS_DIR", str(tmp_path))
    folder = tmp_path / "local-test"
    folder.mkdir()
    (folder / "fixture.txt").write_bytes(payload)
    monkeypatch.setattr(local_speech.httpx, "Client", lambda **_: pytest.fail("client created"))
    monkeypatch.setattr(local_speech, "_replace_file", lambda *_: pytest.fail("verified file rewritten"))
    steps = []
    assert local_speech.install("test", progress=steps.append, copies=[]) == folder
    assert steps == [1]


def test_only_windows_sharing_errors_are_retried(monkeypatch):
    sharing = PermissionError()
    sharing.winerror = 32
    replace = Mock(side_effect=[sharing, None, PermissionError()])
    monkeypatch.setattr(local_speech.os, "replace", replace)
    monkeypatch.setattr(local_speech.time, "sleep", Mock())
    local_speech._replace_file(Path("fake"), Path("fake"))
    with pytest.raises(PermissionError):
        local_speech._replace_file(Path("fake"), Path("fake"))
    assert replace.call_count == 3
