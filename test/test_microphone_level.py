"""Synthetic PCM and private command output only. No driver, file, model or live input."""
from array import array
import asyncio
from contextlib import contextmanager, redirect_stdout, redirect_stderr
import errno
from io import StringIO
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_voice as cli
from skydive_pipeline import microphone, microphone_level as meter, voice_guard


def pcm(value, count=480):
    return (array("h", [value]) * count).tobytes()


class Levels(unittest.TestCase):
    def test_quiet_floor_and_continuous_signal_across_split_windows(self):
        state = meter._Meter()
        state.feed(pcm(0))
        self.assertEqual((state.result(), state.level), ("quiet", 0))
        state.feed(pcm(184, 1440))  # Just below -45 dBFS.
        state.feed(pcm(185, 1280))
        state.feed(pcm(0, 160))
        state.feed(pcm(-185, 1439))
        self.assertEqual(state.result(), "quiet")
        state.feed(pcm(-185, 1))
        self.assertEqual((state.result(), state.level), ("signal", 25))

    def test_overload_requires_three_consecutive_near_full_scale_samples_on_either_polarity(self):
        for value in (32760, 32767, -32760, -32768):
            with self.subTest(value=value):
                state = meter._Meter()
                state.feed(pcm(32759, 1440))
                state.feed(pcm(value, 2) + pcm(0, 1) + pcm(value, 2))
                self.assertEqual((state.result(), state.level), ("signal", 100))
                state.feed(pcm(value, 1))
                self.assertEqual(state.result(), "clipped")


class InputCheck(unittest.TestCase):
    def setUp(self):
        self.now, self.inbox, self.pre_stop = 0., None, False
        self.closed = False
        self.enterContext(patch.object(meter, "monotonic", lambda: self.now))
        self.lease = self.enterContext(patch.object(voice_guard, "microphone_lease"))
        self.enterContext(patch.object(voice_guard, "stop_guard", self.guard))
        self.speak = self.enterContext(patch.object(cli, "speak", return_value=True))
        self.voices = self.enterContext(patch.object(cli, "voices", return_value=[]))
        self.inputs = self.enterContext(patch.object(cli, "inputs", return_value=[]))
        self.enterContext(patch.dict(os.environ, SKYUSE_MIC_DEVICE="7", SKYUSE_MIC_DEVICE_KEY="b" * 64))
        self.info = dict(index=0, hostapi=0, name="DeviceSentinel", max_input_channels=1,
                         max_output_channels=0, default_samplerate=16000, default_low_input_latency=.01,
                         default_high_input_latency=.1, default_low_output_latency=0., default_high_output_latency=0.)
        self.key = microphone.input_key(self.info, "HostSentinel")
        self.selection = ["--mic-device", "0", "--mic-device-key", self.key]
        self.sd = SimpleNamespace(PortAudioError=RuntimeError, RawInputStream=MagicMock(), check_input_settings=Mock(),
                                  query_devices=Mock(return_value=self.info),
                                  query_hostapis=Mock(return_value={"name": "HostSentinel"}))
        self.source = Mock(side_effect=self.packets)
        sources = SimpleNamespace(mic_chunks=self.source, CHUNK_MS=30, resample=lambda raw, src, dst: raw)
        self.enterContext(patch.dict(sys.modules, {"sounddevice": self.sd, "freefall.audio.sources": sources,
                                                  "freefall.audio.local_speech": None, "skyuse_dictate": None}))

    @contextmanager
    def guard(self, inbox, seconds):
        self.inbox = inbox
        if self.pre_stop:
            inbox.stop("manual_stop")
        yield

    async def packets(self, rate):
        try:
            for self.now, chunk in self.stream:
                yield chunk, rate
        finally:
            self.closed = True

    def run_check(self, expected, *args):
        flushes = []
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as error:
            out.flush = lambda: flushes.append(self.now)
            code = cli.main(["--test-input", *args])
        self.assertEqual(error.getvalue(), "")
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(rows[-1], {"result": expected})
        self.assertEqual(code, int(expected not in ("signal", "quiet", "clipped")))
        self.assertEqual(len(flushes), len(rows))
        for row in rows[:-1]:
            self.assertEqual(set(row), {"level"})
            self.assertIs(type(row["level"]), int)
            self.assertTrue(0 <= row["level"] <= 100)
        for first, second in zip(flushes[:-2], flushes[1:-1]):
            self.assertGreaterEqual(second - first, .08999)
        self.assertEqual(os.environ["SKYUSE_MIC_DEVICE"], "7")
        self.assertEqual(os.environ["SKYUSE_MIC_DEVICE_KEY"], "b" * 64)
        self.inputs.assert_not_called()
        self.voices.assert_not_called()
        self.speak.assert_not_awaited()
        if self.inbox:
            self.assertIsNone(self.inbox.notify)
        return [row["level"] for row in rows[:-1]]

    def test_default_ignores_ambient_selection_and_reports_only_rate_limited_levels(self):
        self.stream = [(3.9 + i * .03, pcm(0 if i < 10 else 3300)) for i in range(166)]
        # 166 x 480 + 320 samples is the full five seconds. The excess must not count.
        self.stream.append((8.88, pcm(0, 320) + pcm(-32768, 160)))
        levels = self.run_check("signal")
        self.assertTrue(self.closed)
        self.assertTrue(35 <= len(levels) <= 56)
        self.assertEqual(levels[0], 0)
        self.assertGreater(max(levels), 60)
        self.source.assert_called_once_with(rate=16000)
        self.sd.RawInputStream.assert_not_called()
        self.lease.return_value.__exit__.assert_called_once()

    def test_pinned_input_uses_real_binding_checks_and_closes_at_the_sample_limit(self):
        manager = self.sd.RawInputStream.return_value
        stream = manager.__enter__.return_value
        stream.read_available, stream.active = 480, True
        stream.read.return_value = (pcm(-32768), False)
        self.assertEqual(self.run_check("clipped", *self.selection), [100])
        self.sd.query_devices.assert_called_once_with(0, kind="input")
        self.sd.RawInputStream.assert_called_once_with(device=0, samplerate=16000, channels=1,
                                                       dtype="int16", blocksize=480)
        self.assertEqual(stream.read.call_count, 167)
        manager.__exit__.assert_called_once()
        self.source.assert_not_called()

    def test_changed_device_or_missing_index_never_uses_a_replacement_or_default(self):
        self.info["name"] = "ReplacementSentinel"
        self.assertEqual(self.run_check("unavailable", *self.selection), [])
        self.sd.query_devices.side_effect = ValueError("DeviceSentinel")
        self.assertEqual(self.run_check("unavailable", *self.selection), [])
        self.assertEqual(self.sd.query_devices.call_count, 2)
        self.sd.RawInputStream.assert_not_called()
        self.source.assert_not_called()

    def test_rejects_partial_malformed_or_ambiguous_pairs_before_opening(self):
        for values in (self.selection[:2], self.selection[2:], self.selection * 2,
                       ["--mic-device", "1000000", *self.selection[2:]],
                       ["--mic-device", "-1", *self.selection[2:]], [*self.selection[:3], "bad"]):
            self.assertEqual(self.run_check("unavailable", *values), [])
        self.lease.assert_not_called()
        self.source.assert_not_called()
        self.sd.query_devices.assert_not_called()

    def test_existing_owner_and_explicit_os_busy_do_not_trigger_a_second_open(self):
        self.lease.return_value.__enter__.side_effect = voice_guard.VoiceBusy()
        self.assertEqual(self.run_check("busy"), [])
        self.source.assert_not_called()
        self.lease.return_value.__enter__.side_effect = None
        self.source.side_effect = OSError(errno.EBUSY, "DeviceSentinel")
        self.assertEqual(self.run_check("busy"), [])
        self.source.assert_called_once()
        self.sd.RawInputStream.assert_not_called()

    def test_startup_and_capture_use_distinct_deadlines_and_discard_late_frames(self):
        self.stream = [(4.1, pcm(3200))]
        self.assertEqual(self.run_check("unavailable"), [])
        self.assertTrue(self.closed)
        self.now, self.closed = 0., False
        self.stream = [(2., pcm(0)), (6.97, pcm(0)), (7.01, pcm(32767))]
        self.assertEqual(self.run_check("quiet"), [0, 0])
        self.assertTrue(self.closed)
        self.now = 0.
        self.stream = [(2., pcm(0)), (7.1, pcm(0))]
        self.assertEqual(self.run_check("unavailable"), [0])

    def test_silent_driver_timeout_before_first_packet_closes_the_pending_source(self):
        async def hold(rate):
            try:
                await asyncio.Event().wait()
                yield pcm(0), rate
            finally:
                self.closed = True

        self.source.side_effect = hold
        with patch.object(meter, "_STARTUP", 0):
            self.assertEqual(self.run_check("unavailable"), [])
        self.assertTrue(self.closed)
        self.lease.return_value.__exit__.assert_called_once()

    def test_stop_before_open_or_during_pending_input_releases_the_lease(self):
        self.pre_stop = True
        self.assertEqual(self.run_check("stopped"), [])
        self.source.assert_not_called()
        self.pre_stop = False

        async def hold(rate):
            try:
                yield pcm(0), rate
                self.inbox.stop("manual_stop")
                await asyncio.Event().wait()
            finally:
                self.closed = True

        self.source.side_effect = hold
        self.assertEqual(self.run_check("stopped"), [0])
        self.assertTrue(self.closed)
        self.assertEqual(self.lease.return_value.__exit__.call_count, 2)

    def test_studio_stop_and_owner_eof_interrupt_the_wait_for_audio(self):
        async def hold(rate):
            await asyncio.sleep(.8)
            self.fail("Stop should interrupt a pending read")
            yield pcm(0), rate

        self.source.side_effect = hold
        for event in (b'{"op":"stop"}\n', b''):
            r, w = os.pipe()
            with os.fdopen(w, "wb") as writer:
                writer.write(event)
            with os.fdopen(r, "rb") as reader, patch.object(sys, "stdin", reader):
                self.assertEqual(self.run_check("stopped", "--stdio"), [])

    def test_empty_truncated_or_ended_stream_is_not_a_quiet_result(self):
        for data in ([], [(0., b"")], [(0., b"\0")], [(0., pcm(0))]):
            self.stream, self.closed = data, False
            self.run_check("unavailable")
            self.assertTrue(self.closed)

    def test_listing_preview_and_invalid_combinations_never_open_audio_input(self):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(cli.main(["--list"]), 0)
            self.assertEqual(cli.main(["--preview"]), 0)
            for mode in ("--list", "--preview"):
                with self.assertRaises(SystemExit):
                    cli.main([mode, *self.selection])
                with self.assertRaises(SystemExit):
                    cli.main([mode, "--test-input"])
        self.inputs.assert_called_once_with()
        self.voices.assert_called_once_with()
        self.speak.assert_awaited_once()
        self.lease.assert_not_called()
        self.source.assert_not_called()
        self.sd.RawInputStream.assert_not_called()


if __name__ == "__main__":
    unittest.main()
