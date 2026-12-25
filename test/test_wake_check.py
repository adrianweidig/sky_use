"""Synthetic wake checks. Never open a device, profile, speech model or network."""
from array import array
import asyncio
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import errno
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skyuse_dictate as dictate
from skydive_pipeline import live_voice, microphone_level as meter, voice_guard
from skydive_pipeline.microphone import input_key, pcm16
from skydive_pipeline.studio_commands import BUNDLED_STT


def pcm(value, count=80000):
    return (array("h", [value]) * count).tobytes()


def packets(*runs, start=0.):
    """30 ms device packets, padded to the five-second measurement boundary."""
    levels = [value for count, value in runs for _ in range(count)]
    levels.extend([0] * (167 - len(levels)))
    return [(start + i * .03, pcm(value, 480)) for i, value in enumerate(levels)]


class ModelError(RuntimeError):
    pass


class WakeCheck(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.profile = Path(root)
        env = dict.fromkeys(("HOME", "USERPROFILE", "XDG_STATE_HOME", "LOCALAPPDATA", "FREEFALL_MODELS_DIR"), root)
        env.update(SKYUSE_MIC_DEVICE="7", SKYUSE_MIC_DEVICE_KEY="b"*64, FREEFALL_STT_LANGUAGE="fr",
                   HF_HUB_OFFLINE="0", FREEFALL_STT_CUSTOM_WORDS="Example")
        self.enterContext(patch.dict(os.environ, env))
        os.environ.pop("TRANSFORMERS_OFFLINE", None)
        self.before = {name: os.getenv(name) for name in (*env, "TRANSFORMERS_OFFLINE")}
        self.spawn = self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))
        self.connect = self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.lease = self.enterContext(patch.object(voice_guard, "microphone_lease"))
        self.enterContext(patch.object(voice_guard, "stop_guard", self.guard))
        self.inbox, self.pre_stop, self.closed, self.now = None, False, False, 0.
        self.enterContext(patch.object(meter, "monotonic", lambda: self.now))
        self.source = self.enterContext(patch.object(meter.microphone, "pcm16", side_effect=self.packets))
        self.stream = packets((10, 1200))
        self.decode = AsyncMock(return_value="Jarvis.")
        self.local = SimpleNamespace(
            problem=Mock(return_value=None), installed=Mock(return_value=True), is_local=Mock(return_value=True),
            LocalSpeechError=ModelError, install=Mock(side_effect=AssertionError),
            LocalTranscription=Mock(return_value=SimpleNamespace(transcribe=self.decode)))
        self.spell = Mock(side_effect=lambda text, words: text.replace("jarvis", words[0]))
        # Exercise the shipped, pure-Python EnergyVAD on synthetic packets.
        # Avoid importing the optional providers from freefall.audio.__init__.
        audio = ModuleType("freefall.audio")
        audio.__path__ = [str(ROOT / "vendor/freefall/src/freefall/audio")]
        audio.local_speech = self.local
        self.enterContext(patch.dict(sys.modules, {
            "freefall": SimpleNamespace(audio=audio), "freefall.audio": audio,
            "freefall.audio.local_speech": self.local,
            "freefall.audio.utterance": SimpleNamespace(clean_transcript=str.strip),
            "freefall.audio.vocab": SimpleNamespace(canonical_spelling=self.spell),
        }))
        self.enterContext(patch.object(dictate, "speech_settings", side_effect=lambda: (
            os.getenv("FREEFALL_STT_LANGUAGE"), (os.getenv("FREEFALL_STT_CUSTOM_WORDS"),))))
        self.enterContext(patch.object(dictate.voice_words, "read", return_value=("Jarvis",)))

    @contextmanager
    def guard(self, inbox, seconds):
        self.inbox = inbox
        if self.pre_stop:
            inbox.stop("manual_stop")
        yield

    async def packets(self, rate):
        self.closed = False
        self.selection = os.getenv("SKYUSE_MIC_DEVICE"), os.getenv("SKYUSE_MIC_DEVICE_KEY")
        self.offline = os.getenv("HF_HUB_OFFLINE"), os.getenv("TRANSFORMERS_OFFLINE")
        self.checked = self.local.problem.called and self.local.installed.called
        try:
            for self.now, data in self.stream:
                yield data
        finally:
            self.closed = True

    def check(self, expected, *, recognizing=None, variant=None, **options):
        self.rows = []

        def emit(**row):
            if "stage" in row:
                self.assertTrue(self.closed)
            self.rows.append(row)

        args = dict(device=None, key=None, word="Jarvis", stt=BUNDLED_STT[0], hear="auto")
        self.now = 0.
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            result = meter.check_phrase(emit=emit, **(args | options))
        self.assertEqual(result, expected)
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        self.assertEqual({name: os.getenv(name) for name in self.before}, self.before)
        self.assertEqual(list(self.profile.iterdir()), [])
        self.local.install.assert_not_called()
        self.spawn.assert_not_called()
        self.connect.assert_not_called()
        if self.inbox:
            self.assertIsNone(self.inbox.notify)
        if recognizing is None:
            recognizing = expected in ("matched", "missed")
        levels = self.rows
        if variant is not None:
            self.assertEqual(levels[-1], {"variant": variant})
            levels = levels[:-1]
        if recognizing:
            self.assertEqual(levels[-1], {"stage": "recognizing"})
            levels = levels[:-1]
        self.assertLessEqual(len(levels), 80)
        for row in levels:
            self.assertEqual(set(row), {"level"})
            self.assertIs(type(row["level"]), int)
            self.assertTrue(0 <= row["level"] <= 100)

    def test_exact_capture_limit_selection_language_and_spelling(self):
        self.stream = packets((143, 1200), start=3.9)
        self.stream[-1] = (8.88, pcm(0, 320))

        async def transcribe(data, rate):
            self.assertTrue(self.closed)
            self.assertEqual(self.rows[-1], {"stage": "recognizing"})
            self.assertEqual(rate, 16000)
            self.assertEqual(len(data), 160000)
            self.assertEqual(data, pcm(1200, 143*480) + pcm(0, 80000-143*480))
            return " jarvis! "

        self.decode.side_effect = transcribe
        with patch.object(live_voice, "decode_heard", wraps=live_voice.decode_heard) as decode:
            self.check("matched", device=0, key="a"*64, stt=BUNDLED_STT[-1], hear="it")
        self.assertTrue(self.checked)
        self.assertEqual(self.selection, ("0", "a"*64))
        self.assertEqual(self.offline, ("1", "1"))
        self.source.assert_called_once_with(16000)
        self.local.LocalTranscription.assert_called_once_with(BUNDLED_STT[-1], "it", custom_words=("Example",))
        self.spell.assert_called_once_with("jarvis!", ("Jarvis",))
        decode.assert_called_once_with("Jarvis!", "Jarvis")
        self.decode.assert_awaited_once()
        self.assertTrue(35 <= len(self.rows) - 1 <= 56)
        self.lease.return_value.__exit__.assert_called_once()

    def test_recognizer_gets_the_same_packets_as_standby_including_pre_roll_and_pause(self):
        self.stream = packets((30, 0), (14, 1200))
        # Split one quiet packet inside the pre-roll. Repacking the samples
        # before VAD would now change the start of the recognition buffer.
        self.stream[26:27] = [(.78, pcm(0, 160)), (.79, pcm(0, 320))]

        async def sample(rate):
            for _, packet in self.stream:
                yield packet

        async def standby():
            session = dictate.MicrophoneSession()
            session.standby = True
            with patch.object(dictate, "pcm16", sample), dictate.microphone_status(None, session=session):
                return await dictate.microphone()

        expected, rate = asyncio.run(standby())
        self.assertLess(len(expected), 160000)
        self.assertTrue(expected.endswith(pcm(1200, 14*480) + pcm(0, 24*480)))
        self.check("matched")
        self.decode.assert_awaited_once_with(expected, rate)
        self.source.assert_called_once_with(16000)

    def test_partial_or_second_phrase_is_never_transcribed_or_suggested(self):
        with patch.object(live_voice, "alternate_candidate") as propose:
            for runs in (((167, 1300),), ((12, 1300), (24, 0), (9, 1300)),
                         ((12, 1300), (149, 0), (6, 1300))):
                with self.subTest(runs=runs):
                    self.stream = packets(*runs)
                    self.check("missed", recognizing=False, suggest=True)
                    self.assertTrue(self.closed)
            self.stream = packets((12, 1300), (24, 0), (9, 1300), (8, -32768))
            self.check("clipped", suggest=True)
            self.decode.assert_not_awaited()
            propose.assert_not_called()

    def test_deadline_inside_a_packet_cannot_complete_a_phrase_or_hide_a_second_start(self):
        # The 700 ms pause would first end at 5.01 s with intact 30 ms packets.
        self.stream = packets((143, 1200))
        self.check("missed", recognizing=False)
        # A second onset crosses 90 ms during the in-budget part of the final packet.
        self.stream = packets((9, 1200), (154, 0), (4, 1300))
        self.stream[162:164] = [(4.86, pcm(0, 640)), (4.9, pcm(1300, 320))]
        self.check("missed", recognizing=False)
        self.decode.assert_not_awaited()

    def test_confirmed_alternate_only_matches_a_standalone_word(self):
        self.check("failed", alternate="Another")
        self.source.assert_not_called()
        with patch.object(live_voice, "alternate_candidate") as propose, \
                patch.object(live_voice, "decode_heard", wraps=live_voice.decode_heard) as decode:
            self.decode.return_value = "Jarvys."
            self.check("matched", alternate="Jarvys", suggest=True)
            decode.assert_called_once_with("Jarvys.", "Jarvis", alternate="Jarvys")
            self.decode.return_value = "Jarvys, apri Note."
            self.check("missed", alternate="Jarvys", suggest=True)
            propose.assert_not_called()

    def test_only_explicit_opt_in_can_return_one_close_spelling(self):
        with patch.object(live_voice, "alternate_candidate", wraps=live_voice.alternate_candidate) as propose:
            self.check("matched", suggest=True)
            self.decode.return_value = "Jarvys!"
            self.check("missed")
            self.check("missed", suggest=1)
            propose.assert_not_called()
            self.check("missed", suggest=True, variant="Jarvys")
            propose.assert_called_once_with("Jarvis", "Jarvys!")
            for text in ("Jarvys, apri Note.", "name@example.test", "Someone", "Stop", ""):
                self.decode.return_value = text
                self.check("missed", suggest=True)

    def test_only_the_wake_phrase_matches_never_a_command_or_stop(self):
        for text, word, expected in (("Sky Use。", "SkyUse", "matched"), ("Ciao Luna!", "Ciao Luna", "matched"),
                                     ("Ciao Luna, apri Note", "Ciao Luna", "missed"),
                                     ("Jarvis, stop", "Jarvis", "missed"), ("JarvisX", "Jarvis", "missed"),
                                     ("Clicca qui", "Jarvis", "missed"), ("", "Jarvis", "missed")):
            with self.subTest(text=text):
                self.decode.return_value = text
                self.check(expected, word=word)
                self.assertEqual(self.selection, (None, None))
                self.local.LocalTranscription.assert_called_with(BUNDLED_STT[0], "fr", custom_words=("Example",))

    def test_only_installed_bundled_models_and_valid_settings_before_open(self):
        self.check("model", stt="external:example")
        self.check("failed", word="Stop")
        self.check("failed", hear="unknown")
        self.check("unavailable", device=0)
        self.lease.assert_not_called()
        for field, value in (("is_local", False), ("problem", "PrivateError"), ("installed", False)):
            with patch.object(self.local, field, return_value=value):
                self.check("model")
        with patch.dict(sys.modules, {"freefall.audio": None}):
            self.check("model")
        self.source.assert_not_called()
        self.local.LocalTranscription.assert_not_called()

    def test_quiet_overload_disconnected_or_invalid_audio_never_transcribed(self):
        for stream, expected in (([(0., pcm(0))], "quiet"), ([(0., pcm(-32768))], "clipped"),
                                 ([(0., b"N")], "unavailable"), ([(0., pcm(3000, 480))], "unavailable"),
                                 ([(4.1, pcm(3000))], "unavailable")):
            self.stream = stream
            self.check(expected)
            self.assertTrue(self.closed)
        self.decode.assert_not_awaited()

    def test_busy_or_stop_before_open_and_driver_failure(self):
        self.lease.return_value.__enter__.side_effect = voice_guard.VoiceBusy()
        self.check("busy")
        self.lease.return_value.__enter__.side_effect = None
        self.pre_stop = True
        self.check("stopped")
        self.pre_stop = False
        with patch.object(sys, "stdin", None):
            self.check("stopped", stdio=True)
        self.source.assert_not_called()
        self.source.side_effect = OSError(errno.EBUSY, "PrivateDevice")
        self.check("busy")
        self.source.side_effect = RuntimeError("PrivateDevice")
        self.check("unavailable", device=4, key="a"*64)
        self.assertEqual(self.source.call_count, 2)
        self.decode.assert_not_awaited()

    def test_reused_input_index_cannot_fall_back_to_another_microphone(self):
        info = dict(index=2, hostapi=0, name="Original", max_input_channels=1, max_output_channels=0,
                    default_samplerate=16000, default_low_input_latency=.01, default_high_input_latency=.1,
                    default_low_output_latency=0., default_high_output_latency=0.)
        key = input_key(info, "Host")
        info["name"] = "Replacement"
        driver = SimpleNamespace(PortAudioError=RuntimeError, query_devices=Mock(return_value=info),
                                 query_hostapis=Mock(return_value={"name": "Host"}), RawInputStream=Mock())
        sources = SimpleNamespace(mic_chunks=Mock(), CHUNK_MS=30, resample=Mock())
        self.source.side_effect = pcm16
        with patch.dict(sys.modules, {"sounddevice": driver, "freefall.audio.sources": sources}):
            self.check("unavailable", device=2, key=key)
        driver.query_devices.assert_called_once_with(2, kind="input")
        driver.query_hostapis.assert_called_once_with(0)
        driver.RawInputStream.assert_not_called()
        sources.mic_chunks.assert_not_called()
        self.decode.assert_not_awaited()

    def test_stop_during_recording_discards_partial_audio(self):
        async def source(rate):
            try:
                yield pcm(1300, 2400)
                self.inbox.stop("manual_stop")
                await asyncio.sleep(.2)
            finally:
                self.closed = True

        self.source.side_effect = source
        self.check("stopped")
        self.assertTrue(self.closed)
        self.decode.assert_not_awaited()
        self.lease.return_value.__exit__.assert_called_once()

    def test_stdio_stop_and_owner_eof_cancel_recognition(self):
        for event in (b'{"op":"stop"}\n', b""):
            r, w = os.pipe()
            with os.fdopen(r, "rb") as reader, os.fdopen(w, "wb") as writer, patch.object(sys, "stdin", reader):
                async def wait(data, rate):
                    writer.write(event)
                    writer.close()
                    await asyncio.sleep(1)
                    return "Jarvis"

                self.decode.side_effect = wait
                self.check("stopped", stdio=True, recognizing=True)
                self.assertTrue(self.closed)
        self.assertEqual(self.lease.return_value.__exit__.call_count, 2)

    def test_native_decode_timeout_does_not_wait_for_a_blocked_thread(self):
        release, finished = threading.Event(), threading.Event()

        def blocked():
            release.wait(2)
            finished.set()
            return "Jarvis"

        async def recognize(data, rate):
            return await asyncio.to_thread(blocked)

        self.decode.side_effect = recognize
        try:
            with patch.object(dictate, "RECOGNITION_SECONDS", .1):
                self.check("failed", recognizing=True)
            self.assertFalse(finished.is_set())
            self.lease.return_value.__exit__.assert_called_once()
        finally:
            release.set()
        self.assertTrue(finished.wait(1))

    def test_recognition_errors_never_expose_diagnostics(self):
        for error, expected in ((ModelError("PrivateModel"), "model"), (ValueError("PrivateText"), "failed")):
            self.decode.side_effect = error
            self.check(expected, recognizing=True)

    def test_meter_requires_neither_recording_buffer_nor_recognizer(self):
        levels = []
        self.stream = [(0., pcm(1200))]
        with patch.dict(sys.modules, {"skyuse_dictate": None, "freefall.audio": None, "freefall.audio.vad": None}):
            self.assertEqual(meter.check(None, None, levels.append), "signal")
        self.assertEqual(len(levels), 1)
        self.local.problem.assert_not_called()
        self.decode.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
