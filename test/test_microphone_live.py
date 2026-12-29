"""Synthetic Live audio only. No driver, profile, model, screen or network."""
from array import array
import asyncio
from contextlib import aclosing
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
import skyuse_dictate as dictate
import skyuse_voice
from skydive_pipeline import microphone


class PortAudioError(Exception):
    pass


class LiveMicrophone(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from freefall.audio import local_speech, sources
        except ModuleNotFoundError as e:
            self.skipTest("Missing optional dependency " + e.name)
        self.sources = sources
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("SKYUSE_MIC_DEVICE", None)
        os.environ.pop("SKYUSE_MIC_DEVICE_KEY", None)
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch.object(local_speech, "problem", return_value=None))
        self.enterContext(patch.object(dictate, "speech_settings", return_value=("de", ("Example",))))
        self.enterContext(patch.object(dictate.voice_words, "read", return_value=()))
        self.recognizer = self.enterContext(patch.object(local_speech, "LocalTranscription"))
        self.decode = self.recognizer.return_value.transcribe = AsyncMock(return_value="Test sentence.")
        self.info = dict(index=4, hostapi=0, name="Example", max_input_channels=2, max_output_channels=0,
                         default_samplerate=44100.0, default_low_input_latency=.01, default_high_input_latency=.1,
                         default_low_output_latency=0., default_high_output_latency=0.)
        self.host = {"name": "Fixture"}
        self.sd = SimpleNamespace(PortAudioError=PortAudioError, RawInputStream=MagicMock(),
                                  check_input_settings=MagicMock(), query_devices=MagicMock(return_value=self.info),
                                  default=SimpleNamespace(device=[4, -1]),
                                  query_hostapis=MagicMock(side_effect=lambda index=None:
                                                         [self.host] if index is None else self.host))
        self.enterContext(patch.dict(sys.modules, {"sounddevice": self.sd}))
        self.stages = []

    def select_input(self):
        os.environ["SKYUSE_MIC_DEVICE"] = str(self.info["index"])
        os.environ["SKYUSE_MIC_DEVICE_KEY"] = microphone.input_key(self.info, self.host["name"])

    async def test_last_second_wake_and_followup_get_separate_complete_speech_windows(self):
        from skydive_pipeline.live_speech import Speech

        opts = SimpleNamespace(mic=True, stt="whisper:small", wake_word="Jarvis", speak="off",
                               command_seconds=30, lang="de")
        speech = Speech(SimpleNamespace(opts=opts, announce=MagicMock(), check=MagicMock()))
        # 30 ms packets. Speech begins at 19.77 s and 29.79 s respectively.
        turns = iter(((659, 5), (993, 610)))
        waits, closed = [], []
        seconds = 0.

        async def chunks(rate):
            nonlocal seconds
            waits.append(speech.session.wait_start)
            quiet, spoken = next(turns)
            try:
                for count, level in ((quiet, 0), (spoken, 1800), (30, 0)):
                    packet = (array("h", [level]) * 480).tobytes()
                    for _ in range(count):
                        seconds += .03
                        yield packet, rate
            finally:
                closed.append(seconds)

        self.decode.side_effect = ["Jarvis", "Öffne Outlook"]
        with patch.object(self.sources, "mic_chunks", chunks), patch.object(dictate, "monotonic", lambda: seconds):
            self.assertEqual(await speech.hear(), "Öffne Outlook")
        self.assertEqual(waits, [None, 30])
        self.assertGreater(closed[0], 20)
        self.assertGreater(closed[1] - closed[0], 48)
        self.assertEqual(self.decode.await_count, 2)
        self.assertIsNone(speech.session.wait_start)
        self.assertFalse(speech.session._active)

    async def test_listener_keeps_device_open_across_idle_windows(self):
        from skydive_pipeline.companion_live import Live
        from skydive_pipeline.live_listener import Listener

        opts = SimpleNamespace(mic=True, stt="whisper:small", wake_word="Jarvis", speak="off",
                               command_seconds=8, lang="de", apply=False, activate=False, full_access=False,
                               text="", ground="")
        self.assertTrue(Listener.continuous_wait)
        live = Live(SimpleNamespace(is_screen=False), opts, None, MagicMock())
        live.check = MagicMock()
        speech = live.speech
        live.mic = object()
        speech.stage = "opening"
        self.assertFalse(live.event("listening")["mic"])
        speech.stage = "listening"
        self.assertTrue(live.event("listening")["mic"])
        turns = iter(((2150, 7), (15, 60)))
        waits = []
        seconds = 0.
        async def chunks(rate):
            nonlocal seconds
            waits.append((speech.session.standby, speech.session.wait_start))
            quiet, spoken = next(turns)
            for count, level in ((quiet, 0), (spoken, 1800), (30, 0)):
                packet = (array("h", [level]) * 480).tobytes()
                for _ in range(count):
                    seconds += .03
                    yield packet, rate
        self.decode.side_effect = ["Jarvis", "Öffne Outlook"]
        with patch.object(self.sources, "mic_chunks", chunks), patch.object(dictate, "monotonic", lambda: seconds):
            self.assertEqual(await speech.hear(), "Öffne Outlook")
        self.assertEqual(waits, [(True, None), (False, 8)])
        self.assertFalse(speech.session.standby)
        self.assertEqual(self.decode.await_count, 2)

    async def test_live_wall_timer_changes_at_onset_and_rejects_late_packets(self):
        session = dictate.MicrophoneSession()
        session.wait_start = 3
        seconds, timers, remaining = 0., [], []
        original_timeout = asyncio.timeout

        def capture_timeout(duration):
            timer = original_timeout(duration)
            timers.append(timer)
            return timer

        async def chunks(rate):
            nonlocal seconds
            loop = asyncio.get_running_loop()
            remaining.append(timers[0].when() - loop.time())
            for _ in range(4):
                seconds += .03
                yield (array("h", [1800]) * 480).tobytes(), rate
            remaining.append(timers[0].when() - loop.time())
            seconds += 20
            yield bytes(960), rate

        with patch.object(self.sources, "mic_chunks", chunks), patch.object(dictate, "monotonic", lambda: seconds), \
                patch.object(asyncio, "timeout", side_effect=capture_timeout), \
                dictate.microphone_status(self.stages.append, session=session):
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_timeout$"):
                await dictate.microphone()
        self.assertAlmostEqual(remaining[0], 3, delta=.5)
        self.assertAlmostEqual(remaining[1], 20, delta=.5)
        self.assertEqual(self.stages.count("speech"), 1)

    async def test_buffered_speech_cannot_be_accepted_at_a_forced_vad_cutoff(self):
        async def chunks(rate):
            for level in [0] * 66 + [1800] * 700:
                yield (array("h", [level]) * 480).tobytes(), rate

        session = dictate.MicrophoneSession()
        session.wait_start = 3
        with patch.object(self.sources, "mic_chunks", chunks), dictate.microphone_status(None, session=session):
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_timeout$"):
                await dictate.transcribe("whisper:small")
        self.decode.assert_not_awaited()

    async def test_manual_dictation_keeps_one_overall_twenty_second_limit(self):
        async def chunks(rate):
            for level in [0] * 659 + [1800] * 5 + [0] * 30:
                yield (array("h", [level]) * 480).tobytes(), rate

        with patch.object(self.sources, "mic_chunks", chunks), dictate.microphone_status(self.stages.append):
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_timeout$"):
                await dictate.transcribe("whisper:small")
        self.assertIn("speech", self.stages)
        self.decode.assert_not_awaited()

    async def test_expired_or_invalid_start_window_never_opens_input(self):
        session = dictate.MicrophoneSession()
        self.select_input()
        for value in (True, 2, 31, 3.5):
            session.wait_start = value
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_microphone$"):
                with dictate.microphone_status(self.stages.append, session=session):
                    await dictate.microphone()
        session.wait_start = 8
        seconds = 0.
        with patch.object(dictate, "monotonic", lambda: seconds), \
                dictate.microphone_status(self.stages.append, session=session):
            seconds = 8.1
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_timeout$"):
                await dictate.microphone()
        self.assertFalse(session._active)
        self.assertIsNone(session.wait_start)
        self.sd.query_devices.assert_not_called()
        self.sd.RawInputStream.assert_not_called()

    async def test_new_start_window_cannot_reuse_a_reassigned_microphone_after_wake(self):
        self.select_input()
        session = dictate.MicrophoneSession()
        stream = self.sd.RawInputStream.return_value.__enter__.return_value
        stream.active, stream.read_available = True, 1323
        stream.read.side_effect = [((array("h", [level]) * 1323).tobytes(), False)
                                   for level in [1800] * 5 + [0] * 30]
        self.decode.return_value = "Jarvis"
        with dictate.microphone_status(self.stages.append, session=session):
            self.assertEqual(await dictate.transcribe("whisper:small"), "Jarvis")
        self.info["name"] = "Replacement"
        session.wait_start = 30
        with dictate.microphone_status(self.stages.append, session=session):
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_microphone$"):
                await dictate.transcribe("whisper:small")
        self.assertEqual(self.sd.query_devices.call_count, 2)
        self.sd.RawInputStream.assert_called_once()
        self.decode.assert_awaited_once()
        self.assertIsNone(session.wait_start)

    async def test_quiet_then_speech_reuses_only_the_session_recognizer(self):
        owner = threading.get_ident()

        def report(stage):
            self.assertEqual(threading.get_ident(), owner)
            self.stages.append(stage)

        async def chunks(rate):
            try:
                for amplitude in [0] * 101 + [1800] * 5 + [0] * 30:
                    yield (array("h", [amplitude]) * 480).tobytes(), rate
            finally:
                self.stages.append("closed")

        self.enterContext(patch.object(self.sources, "mic_chunks", chunks))
        session = dictate.MicrophoneSession()
        for _ in range(2):
            with dictate.microphone_status(report, session=session):
                self.assertEqual(await dictate.transcribe("parakeet:v3"), "Test sentence.")
        self.assertEqual(self.stages, ["opening", "listening", "quiet", "speech", "closed", "transcribing"] * 2)
        self.recognizer.assert_called_once_with("parakeet:v3", "de", custom_words=("Example",))
        with dictate.microphone_status(report, session=session):
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_model$"):
                await dictate.transcribe("whisper:small")
        await dictate.transcribe("whisper:small")
        self.assertEqual(self.recognizer.call_count, 2)
        self.assertEqual(self.stages[-2:], ["transcribing", "closed"])

    async def test_only_unsupported_open_can_retry_at_native_stereo_rate(self):
        manager = MagicMock()
        stream = manager.__enter__.return_value
        stream.active, stream.read_available = True, 1323
        stream.read.side_effect = [((array("h", [level, 0]) * 1323).tobytes(), False)
                                   for level in [2400] * 5 + [0] * 30]
        self.sd.RawInputStream.side_effect = [PortAudioError("private", -9997), manager]
        self.sd.check_input_settings.side_effect = [PortAudioError("private", -9998), None]
        with dictate.microphone_status(self.stages.append):
            await dictate.transcribe("parakeet:v3")
        self.assertEqual(self.sd.RawInputStream.call_count, 2)
        self.sd.RawInputStream.assert_called_with(device=4, samplerate=44100, channels=2,
                                                  dtype="int16", blocksize=1323)
        manager.__exit__.assert_called_once()
        pcm, rate = self.decode.await_args.args
        self.assertEqual((rate, len(pcm), max(array("h", pcm))), (16000, 34 * 960, 1200))
        self.assertEqual(self.stages, ["opening", "listening", "speech", "transcribing"])

    async def test_three_channel_array_uses_verified_device_and_native_frame_stride(self):
        self.info.update(max_input_channels=3, default_samplerate=48000.)
        self.select_input()
        bad = PortAudioError("unsupported", -9998)
        self.sd.check_input_settings.side_effect = [bad, bad, None]
        stream = self.sd.RawInputStream.return_value.__enter__.return_value
        stream.active, stream.read_available = True, 1440
        stream.read.return_value = ((array("h", [9000, 0, -3000]) * 1440).tobytes(), False)
        async with aclosing(microphone.pcm16(16000)) as source:
            self.assertEqual(await anext(source), (array("h", [2000])*480).tobytes())
        self.sd.RawInputStream.assert_called_once_with(device=4, samplerate=48000, channels=3,
                                                     dtype="int16", blocksize=1440)
        self.sd.check_input_settings.side_effect = [bad, PortAudioError("access denied", -9999)]
        with self.assertRaises(PortAudioError):
            await anext(microphone.pcm16(16000))
        self.sd.RawInputStream.assert_called_once()

    async def test_invalid_or_unavailable_selection_cannot_open_another_input(self):
        self.select_input()
        for value in ("-1", "", "1.5", " 4", "name", "3"):
            with self.subTest(value=value), patch.dict(os.environ, SKYUSE_MIC_DEVICE=value):
                with self.assertRaisesRegex(dictate.DictationError, "^dictation_microphone$"):
                    await dictate.transcribe("parakeet:v3")
        self.sd.query_devices.assert_called_once_with(3, kind="input")
        self.sd.RawInputStream.assert_not_called()
        self.decode.assert_not_awaited()

    async def test_unpaired_or_malformed_input_never_uses_default(self):
        for stale in ({"SKYUSE_MIC_DEVICE": "4"}, {"SKYUSE_MIC_DEVICE_KEY": "a" * 64},
                      {"SKYUSE_MIC_DEVICE": "4", "SKYUSE_MIC_DEVICE_KEY": "invalid"}):
            with self.subTest(stale=stale), patch.dict(os.environ, stale):
                with self.assertRaisesRegex(RuntimeError, "^invalid input selection$"):
                    await anext(microphone.pcm16(16000))
        self.sd.RawInputStream.assert_not_called()
        self.sd.query_devices.assert_not_called()

    async def test_input_rechecked_on_every_utterance_even_after_truncated_display_name(self):
        self.info.update(index=0, name="A" * 110 + " first")
        with patch.object(self.sd, "query_devices", return_value=[self.info]):
            row, = skyuse_voice.inputs()
            self.sd.default.device[0] = 0
            again, = skyuse_voice.inputs()
        self.assertEqual(row["name"], "A" * 110)
        self.assertEqual(row["key"], again["key"])
        self.assertFalse(row["default"])
        self.assertTrue(again["default"])
        self.sd.RawInputStream.assert_not_called()
        os.environ.update(SKYUSE_MIC_DEVICE=str(row["index"]), SKYUSE_MIC_DEVICE_KEY=row["key"])
        stream = self.sd.RawInputStream.return_value.__enter__.return_value
        stream.active, stream.read_available = True, 1323
        stream.read.return_value = (bytes(2646), False)
        async with aclosing(microphone.pcm16(16000)) as source:
            self.assertEqual(len(await anext(source)), 960)
        for change in ({"name": "A" * 110 + " second"}, {"default_samplerate": 48000.0},
                       {"max_input_channels": 1}, {"hostapi": 1}, {"default_low_input_latency": .02}):
            with self.subTest(change=change), patch.dict(self.info, change):
                with self.assertRaisesRegex(RuntimeError, "^unavailable input$"):
                    await anext(microphone.pcm16(16000))
        self.host["name"] = "Replacement"
        with self.assertRaisesRegex(RuntimeError, "^unavailable input$"):
            await anext(microphone.pcm16(16000))
        self.sd.RawInputStream.assert_called_once()
        self.sd.check_input_settings.assert_called_once()

    def test_inventory_skips_malformed_items_instead_of_losing_every_input(self):
        rows = [dict(self.info, index=0, default_samplerate=float("nan")), {"index": 1},
                dict(self.info, index=2, max_input_channels=0), dict(self.info, index=3, hostapi=99), self.info]
        with patch.object(self.sd, "query_devices", return_value=rows):
            row, = skyuse_voice.inputs()
        self.assertEqual(row["index"], 4)
        self.assertTrue(microphone.valid_device_key(row["key"]))
        self.sd.RawInputStream.assert_not_called()

    async def test_permission_denial_and_late_error_never_retry(self):
        self.sd.RawInputStream.side_effect = PortAudioError("private", -9985)
        with self.assertRaisesRegex(dictate.DictationError, "^dictation_microphone$"):
            await dictate.transcribe("parakeet:v3")

        async def interrupted(rate):
            yield bytes(960), rate
            raise PortAudioError("private", -9997)

        with patch.object(self.sources, "mic_chunks", interrupted):
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_microphone$"):
                await dictate.transcribe("parakeet:v3")
        self.sd.query_devices.assert_not_called()
        self.sd.RawInputStream.assert_called_once()
        self.decode.assert_not_awaited()

    async def test_selected_input_overflow_discards_entire_utterance(self):
        from skydive_pipeline import audio_health
        faults = []
        self.enterContext(audio_health.reporting(faults.append))
        self.select_input()
        manager = self.sd.RawInputStream.return_value
        stream = manager.__enter__.return_value
        stream.active, stream.read_available = True, 1323
        stream.read.return_value = (bytes(2646), True)
        with self.assertRaisesRegex(dictate.DictationError, "^dictation_microphone$"):
            await dictate.transcribe("parakeet:v3")
        self.assertEqual(faults, ["input_overflow"])
        self.sd.RawInputStream.assert_called_once_with(device=4, samplerate=44100, channels=1,
                                                       dtype="int16", blocksize=1323)
        manager.__exit__.assert_called_once()
        self.decode.assert_not_awaited()

    async def test_buffer_pressure_is_categorized_once_per_level_without_samples(self):
        from skydive_pipeline import audio_health, live_diagnostics
        faults = []
        self.enterContext(audio_health.reporting(faults.append))
        self.select_input()
        stream = self.sd.RawInputStream.return_value.__enter__.return_value
        stream.active = True
        stream.read.return_value = (bytes(2646), False)
        source = microphone.pcm16(16000)
        try:
            for frames in (1323, 5291, 5292, 8820, 13230, 5292, 26460, 39690):
                stream.read_available = frames
                self.assertEqual(len(await anext(source)), 960)
        finally:
            await source.aclose()
        self.assertEqual(faults, ["input_buffer_120ms", "input_buffer_300ms", "input_buffer_600ms"])
        for code in faults:
            self.assertEqual(live_diagnostics._codes({"event": "voice_diagnostic", "code": code}), (code,))

    async def test_a_short_block_is_distinct_from_a_driver_overflow(self):
        from skydive_pipeline import audio_health
        faults = []
        self.enterContext(audio_health.reporting(faults.append))
        self.select_input()
        stream = self.sd.RawInputStream.return_value.__enter__.return_value
        stream.active, stream.read_available = True, 1323
        stream.read.return_value = (bytes(2644), False)
        with self.assertRaisesRegex(dictate.DictationError, "^dictation_microphone$"):
            await dictate.transcribe("parakeet:v3")
        self.assertEqual(faults, ["input_short_block"])
        self.decode.assert_not_awaited()

    async def test_backlog_cannot_force_a_truncated_command(self):
        self.select_input()
        manager = self.sd.RawInputStream.return_value
        stream = manager.__enter__.return_value
        stream.active, stream.read_available = True, 2646
        stream.read.return_value = (b"xx" * 1323, False)
        with patch.object(dictate, "MIC_SECONDS", .3), self.assertRaisesRegex(
                dictate.DictationError, "^dictation_timeout$"):
            await dictate.transcribe("parakeet:v3")
        self.assertEqual(stream.read.call_count, 10)
        manager.__exit__.assert_called_once()
        self.decode.assert_not_awaited()

    async def test_cancellation_releases_the_bound_device_and_session(self):
        self.select_input()
        manager = self.sd.RawInputStream.return_value
        stream = manager.__enter__.return_value
        stream.active, stream.read_available = True, 0
        session = dictate.MicrophoneSession()

        async def listen():
            with dictate.microphone_status(self.stages.append, session=session):
                await dictate.transcribe("parakeet:v3")

        task = asyncio.create_task(listen())
        await asyncio.sleep(0)
        with self.assertRaisesRegex(dictate.DictationError, "^dictation_microphone$"):
            await listen()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        manager.__exit__.assert_called_once()
        self.assertEqual(self.stages, ["opening"])
        self.decode.assert_not_awaited()
        with dictate.microphone_status(self.stages.append, session=session):
            self.assertEqual(session.recognizer("parakeet:v3"), self.recognizer.return_value)

    async def test_stalled_local_recognizer_reports_progress_then_stops(self):
        cancelled = asyncio.Event()

        async def stalled(pcm, rate):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        self.decode.side_effect = stalled
        self.enterContext(patch.object(dictate, "microphone", return_value=(b"xx" * 480, 16000)))
        self.enterContext(patch.object(dictate, "WARM_SECONDS", 0))
        self.enterContext(patch.object(dictate, "RECOGNITION_SECONDS", .02))
        with dictate.microphone_status(self.stages.append):
            with self.assertRaisesRegex(dictate.DictationError, "^dictation_failed$"):
                await dictate.transcribe("parakeet:v3")
        self.assertTrue(cancelled.is_set())
        self.assertEqual(self.stages, ["transcribing", "warming"])
