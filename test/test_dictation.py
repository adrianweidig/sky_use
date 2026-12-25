"""Local-only command drafts. No microphone, screen, model, credentials or network."""
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import skyuse_dictate as draft
from skydive_pipeline import studio_commands as spec

try:
    from freefall.audio import local_speech, sources, utterance
except ImportError:
    local_speech = None


class FileTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.home/"Test ä.wav"

    def silent(self, *, count=80, rate=8000, channels=1, width=2):
        with wave.open(str(self.file), "wb") as w:
            w.setnchannels(channels)
            w.setframerate(rate)
            w.setsampwidth(width)
            w.writeframes(bytes(width*channels*count))

    def test_only_a_local_model_and_explicit_audio_source(self):
        self.silent(channels=2)
        self.assertEqual(draft.wav_input(self.file), (bytes(160),8000))
        job = spec.dictation(spec.WAV, str(self.file), "parakeet:v3")
        self.assertEqual(job.args,("dictate","--voice-file",str(self.file),"--stt","parakeet:v3"))
        self.assertFalse(job.interactive)
        with self.assertRaises(ValueError):
            spec.dictation(spec.MIC,"","openai:test")
        with self.assertRaises(ValueError):
            spec.dictation(spec.WAV,"","whisper:small")
        with patch.object(draft,"transcribe") as do, contextlib.redirect_stderr(io.StringIO()):
            for args in ([],["--vo"],["--voice","--voice-file","test.wav"],["--voice","--stt","remote"]):
                with self.assertRaises(SystemExit):
                    draft.main(args)
            do.assert_not_called()

    def test_oversize_and_malformed_pcm_are_rejected(self):
        for fields in ({"count":0},{"rate":100},{"count":30*8000+1},{"channels":3},{"width":1}):
            self.silent(**fields)
            with self.assertRaisesRegex(draft.DictationError,"dictation_wav"):
                draft.wav_input(self.file)
        self.silent()
        self.file.write_bytes(self.file.read_bytes()[:-1])
        with self.assertRaisesRegex(draft.DictationError,"dictation_wav"):
            draft.wav_input(self.file)

    def test_cli_failure_has_no_text_path_or_provider_diagnostics(self):
        output = io.StringIO()
        with patch.dict(os.environ), patch.object(draft,"transcribe",side_effect=RuntimeError("private")), \
             contextlib.redirect_stdout(output):
            self.assertEqual(draft.main(["--voice-file",str(self.file)]),2)
        self.assertEqual(json.loads(output.getvalue()),{"applied":0,"error":"dictation_failed"})


@unittest.skipUnless(local_speech, "Requires Freefall companion")
class VoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(draft.Path, "home", return_value=self.home))
        self.enterContext(patch.dict(draft.os.environ, {
            "LOCALAPPDATA": str(self.home), "XDG_STATE_HOME": str(self.home),
            "FREEFALL_STT_LANGUAGE": "", "FREEFALL_STT_CUSTOM_WORDS": "",
        }))
        draft.os.environ.pop("FREEFALL_STT_LANGUAGE")
        draft.os.environ.pop("FREEFALL_STT_CUSTOM_WORDS")
        self.guard = self.enterContext(patch("socket.create_connection",side_effect=AssertionError))
        self.mic = self.enterContext(patch.object(sources,"mic_chunks",side_effect=AssertionError))
        self.health = self.enterContext(patch.object(local_speech,"problem",return_value=None))
        self.stt = self.enterContext(patch.object(local_speech,"LocalTranscription")).return_value
        self.stt.transcribe = AsyncMock(return_value="Test phrase.")
        self.wav = self.enterContext(patch.object(draft,"wav_input",return_value=(bytes(160),8000)))

    def tearDown(self):
        self.guard.assert_not_called()
        self.mic.assert_not_called()

    async def test_only_trusted_vocabulary_and_language_reach_the_selected_local_stt(self):
        profile = self.home / ".config" / "freefall" / "config.toml"
        profile.parent.mkdir(parents=True)
        profile.write_text('stt="hosted:test"\nstt-language="de-AT"\nstt_custom_words=["SkyUse", "skyuse", "Beispiel"]',
                           encoding="utf-8-sig")
        with patch.object(utterance, "heard_speech", return_value=True):
            await draft.transcribe("whisper:small", "test.wav")
        local_speech.LocalTranscription.assert_called_once_with(
            "whisper:small", "de", custom_words=("SkyUse", "Beispiel"))
        with patch.dict(draft.os.environ, {"FREEFALL_STT_LANGUAGE": "en-US", "FREEFALL_STT_CUSTOM_WORDS": "First, Second"}):
            self.assertEqual(draft.speech_settings(), ("en", ("First", "Second")))

    async def test_malformed_vocabulary_stops_before_capture_without_reporting_its_contents(self):
        profile = self.home / ".config" / "freefall" / "config.toml"
        profile.parent.mkdir(parents=True)
        profile.write_text('stt_custom_words="example-private"', encoding="utf-8")
        with self.assertRaisesRegex(draft.DictationError, "^dictation_model$"):
            await draft.transcribe("parakeet:v3")
        self.wav.assert_not_called()
        self.stt.transcribe.assert_not_called()

    async def test_no_model_or_invalid_provider_never_opens_the_microphone(self):
        self.health.return_value = "missing"
        for stt in ("parakeet:v3","openai:demo"):
            with self.assertRaisesRegex(draft.DictationError,"dictation_model"):
                await draft.transcribe(stt)
        self.wav.assert_not_called()
        self.stt.transcribe.assert_not_awaited()

    async def test_silence_stop_and_one_local_sentence_never_dispatch(self):
        with self.assertRaisesRegex(draft.DictationError,"dictation_empty"):
            await draft.transcribe("parakeet:v3","test.wav")
        self.stt.transcribe.assert_not_awaited()
        with patch.object(utterance,"heard_speech",return_value=True):
            self.assertEqual(await draft.transcribe("parakeet:v3","test.wav"), "Test phrase.")
            self.stt.transcribe.return_value = "Stopp!"
            with self.assertRaisesRegex(draft.DictationError,"dictation_cancelled"):
                await draft.transcribe("parakeet:v3","test.wav")

    async def test_bounded_source_closes_before_inference(self):
        trace = []

        async def chunks(rate):
            try:
                yield b"",rate
                raise AssertionError("read past end of utterance")
            finally:
                trace.append("closed")

        async def recognize(*args):
            trace.append("transcribed")
            return "A draft."

        from freefall.audio.vad import EnergyVAD, VADEvent
        self.stt.transcribe.side_effect = recognize
        with patch.object(sources,"mic_chunks",chunks), \
             patch.object(EnergyVAD,"feed",return_value=[VADEvent("end",bytes(80))]), \
             patch.object(utterance,"heard_speech",return_value=True):
            self.assertEqual(await draft.transcribe("parakeet:v3"), "A draft.")
        self.assertEqual(trace,["closed","transcribed"])
        self.wav.assert_not_called()

    async def test_timeout_closes_source_without_partial_text(self):
        closed = asyncio.Event()
        async def pending(rate):
            try:
                await asyncio.Event().wait()
                yield b"", rate
            finally:
                closed.set()
        with patch.object(sources,"mic_chunks",pending), patch.object(draft,"MIC_SECONDS",0.02):
            with self.assertRaisesRegex(draft.DictationError,"dictation_timeout"):
                await draft.transcribe("parakeet:v3")
        self.assertTrue(closed.is_set())
        self.stt.transcribe.assert_not_awaited()
