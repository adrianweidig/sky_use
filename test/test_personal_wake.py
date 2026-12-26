"""Synthetic personal wake streams. No device, recognition model or stored user profile."""
from array import array
import asyncio
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skyuse_voice as cli
from skydive_pipeline import microphone_level, voice_guard, wake_audio as audio, wake_pattern, wake_store


LOUD = (array("h", [1800]) * 480).tobytes()
QUIET = bytes(len(LOUD))
PHRASE = [LOUD] * 9 + [QUIET] * 12
BANK = [((n,) * 16,) * 8 for n in range(10)]
HEADER = b'{"op":"test_word","word":"Jarvis"}\n'


@contextmanager
def packet(payload):
    read, write = os.pipe()
    with os.fdopen(read, "rb") as reader, os.fdopen(write, "wb", buffering=0) as writer:
        writer.write(payload)
        with patch.object(sys, "stdin", reader):
            yield writer


class PersonalWake(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        env = dict.fromkeys(("HOME", "USERPROFILE", "XDG_STATE_HOME", "LOCALAPPDATA"), str(self.root))
        env.update(SKYUSE_MIC_DEVICE="7", SKYUSE_MIC_DEVICE_KEY="b"*64)
        self.enterContext(patch.dict(os.environ, env))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        # Exercise the shipped Python VAD, without importing the optional providers.
        package = ModuleType("freefall.audio")
        package.__path__ = [str(ROOT / "vendor/freefall/src/freefall/audio")]
        self.enterContext(patch.dict(sys.modules, {
            "freefall": SimpleNamespace(audio=package), "freefall.audio": package,
            "freefall.audio.local_speech": None, "skyuse_dictate": None, "sounddevice": None, "numpy": None,
        }))
        self.forbidden = [self.enterContext(patch.object(module, name, side_effect=AssertionError))
                          for module, name in ((cli, "speak"), (cli, "voices"), (cli, "inputs"),
                                               (microphone_level, "check"), (microphone_level, "check_phrase"))]
        self.forbidden += [self.enterContext(patch(name, side_effect=AssertionError))
                           for name in ("subprocess.Popen", "socket.create_connection")]
        self.lease = self.enterContext(patch.object(voice_guard, "microphone_lease"))
        self.enterContext(patch.object(voice_guard, "stop_guard", self.guard))
        self.inbox, self.pre_stop, self.reads = None, False, 0
        self.frames, self.events, self.order = PHRASE, [], []
        self.source = self.enterContext(patch.object(audio.microphone, "pcm16", side_effect=self.stream))
        self.basis = self.enterContext(patch.object(wake_pattern, "_basis", side_effect=lambda: self.order.append("ready")))
        self.features = self.enterContext(patch.object(wake_pattern, "features", side_effect=BANK))
        self.detector = Mock()
        self.detector.matches.return_value = True
        self.build = self.enterContext(patch.object(wake_pattern, "Detector",
                                                   side_effect=lambda bank: self.order.append("validate") or self.detector))
        self.load = self.enterContext(patch.object(wake_store, "load", return_value=tuple(BANK)))
        self.save = self.enterContext(patch.object(wake_store, "save",
                                                  side_effect=lambda word, bank: self.order.append("save")))

    def tearDown(self):
        for action in self.forbidden:
            action.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(os.getenv("SKYUSE_MIC_DEVICE"), "7")
        self.assertEqual(os.getenv("SKYUSE_MIC_DEVICE_KEY"), "b"*64)
        if self.inbox is not None:
            self.assertIsNone(self.inbox.notify)
            self.assertIsNone(self.inbox.pending)
            self.assertEqual(self.lease.return_value.__enter__.call_count,
                             self.lease.return_value.__exit__.call_count)

    @contextmanager
    def guard(self, inbox, seconds):
        self.inbox = inbox
        if self.pre_stop:
            inbox.stop("manual_stop")
        yield

    async def stream(self, rate):
        self.order.append("open")
        self.selection = os.getenv("SKYUSE_MIC_DEVICE"), os.getenv("SKYUSE_MIC_DEVICE_KEY")
        try:
            for frame in self.frames:
                self.reads += 1
                yield frame
        finally:
            self.order.append("closed")

    def run_audio(self, *, learn=False, emit=None):
        self.events = []
        report = emit or (lambda **row: self.events.append(row))
        return audio.run(None, None, report, word="Jarvis", learn=learn)

    def command(self, *args):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            code = cli.main(list(args))
        self.assertEqual(err.getvalue(), "")
        return code, [json.loads(line) for line in out.getvalue().splitlines()]

    def test_learn_skips_short_noise_retries_one_sample_and_stores_only_after_close(self):
        self.frames = [LOUD] + [QUIET]*12 + PHRASE*12
        self.features.side_effect = [BANK[0], None, *BANK[1:]]
        result = self.command("--learn-wake", "--wake-word", "Jarvis", "--mic-device", "2",
                              "--mic-device-key", "a"*64)
        self.assertEqual(result, (0, [{"count": 0}, {"count": 1}, {"retry": 1},
                                     *({"count": i} for i in range(2, 6)), {"more": 5},
                                     *({"count": i} for i in range(6, 11)), {"result": "learned"}]))
        self.assertEqual(self.reads, 13 + 11*len(PHRASE))
        self.assertEqual(self.selection, ("2", "a"*64))
        self.source.assert_called_once_with(16000)
        self.assertEqual(self.order, ["ready", "open", "closed", "validate", "save"])
        self.build.assert_called_once_with(BANK)
        self.save.assert_called_once_with("Jarvis", BANK)
        self.load.assert_not_called()

    def test_no_partial_profile_on_eof_timeout_or_buffered_audio_above_ninety_seconds(self):
        self.frames = PHRASE*9
        self.assertEqual(self.run_audio(learn=True), "unavailable")
        self.assertEqual(self.events[-1], {"count": 9})
        self.frames = [QUIET]*3001
        self.assertEqual(self.run_audio(learn=True), "incomplete")
        self.assertEqual(self.events, [{"count": 0}])
        self.assertEqual(self.order.count("closed"), 2)
        self.build.assert_not_called()
        self.save.assert_not_called()

    def test_pending_stream_times_out_and_closes_in_both_modes(self):
        async def hold(rate):
            try:
                yield QUIET
                await asyncio.sleep(.5)
            finally:
                self.order.append("closed")

        self.source.side_effect = hold
        timeout = asyncio.timeout
        for learn, seconds, expected in ((True, 90, "incomplete"), (False, 8, "quiet")):
            with patch.object(asyncio, "timeout", side_effect=lambda _: timeout(0)) as timer:
                self.assertEqual(self.run_audio(learn=learn), expected)
            timer.assert_any_call(seconds)
            self.assertEqual(self.events, [{"count": 0}])
        self.assertEqual(self.order.count("closed"), 2)
        self.detector.matches.assert_not_called()
        self.save.assert_not_called()

    def test_inconsistent_examples_and_storage_errors_have_fixed_results(self):
        self.frames = PHRASE*10
        self.build.side_effect = ValueError("private sample")
        self.assertEqual(self.run_audio(learn=True), "inconsistent")
        self.save.assert_not_called()
        self.build.side_effect = None
        self.features.side_effect = BANK
        self.save.side_effect = OSError("private path")
        self.assertEqual(self.run_audio(learn=True), "storage")
        self.save.assert_called_once_with("Jarvis", BANK)

    def test_prior_stop_and_stop_during_preparation_prevent_first_open(self):
        self.pre_stop = True
        for learn in (False, True):
            self.assertEqual(self.run_audio(learn=learn), "stopped")
        self.basis.assert_not_called()
        self.load.assert_not_called()
        self.pre_stop = False
        self.basis.side_effect = lambda: self.inbox.stop("manual_stop")
        self.build.side_effect = lambda bank: self.inbox.stop("manual_stop") or self.detector
        for learn in (False, True):
            self.assertEqual(self.run_audio(learn=learn), "stopped")
        self.source.assert_not_called()
        self.save.assert_not_called()

    def test_stop_after_last_count_still_prevents_commit(self):
        def stop(**row):
            if row == {"count": 10}:
                self.inbox.stop("manual_stop")

        self.frames = PHRASE*10
        self.assertEqual(self.run_audio(learn=True, emit=stop), "stopped")
        self.assertIn("closed", self.order)
        self.save.assert_not_called()

    def test_stdio_stop_and_owner_eof_cancel_pending_reads_and_release_worker(self):
        threads = []
        read = microphone_level.Inbox.read

        def watch(inbox, fd):
            threads.append(threading.current_thread())
            read(inbox, fd)

        for flag, end in (("--learn-wake", b'{"op":"stop"}\n'), ("--check-pattern", b"")):
            with packet(HEADER) as writer, patch.object(microphone_level.Inbox, "read", watch):
                async def hold(rate):
                    try:
                        yield QUIET
                        if end:
                            writer.write(end)
                        writer.close()
                        await asyncio.sleep(.8)
                    finally:
                        self.order.append("closed")

                self.source.side_effect = hold
                self.assertEqual(self.command(flag, "--stdio"), (1, [{"count": 0}, {"result": "stopped"}]))
            threads[-1].join(1)
            self.assertFalse(threads[-1].is_alive())
            self.assertIsNone(self.inbox.notify)
        self.assertEqual(self.order.count("closed"), 2)
        self.load.assert_called_once_with("Jarvis")
        self.save.assert_not_called()

    def test_standby_opens_once_and_stops_immediately_at_first_hit_after_a_miss(self):
        notices = []
        self.frames = [LOUD] + [QUIET]*60 + PHRASE*3
        self.detector.matches.side_effect = (False, True)
        self.assertTrue(asyncio.run(audio.wait(self.detector, notices.append)))
        self.assertEqual(notices, ["listening", "wake_missed"])
        self.assertEqual(self.detector.matches.call_count, 2)
        self.assertEqual(self.reads, 61 + len(PHRASE) + 9 + 4)
        self.assertEqual(self.order, ["open", "closed"])
        self.source.assert_called_once_with(16000)

    def test_short_syllable_pause_allows_one_retry_with_the_entire_phrase(self):
        self.frames = [LOUD]*7 + [QUIET]*6 + [LOUD]*8 + [QUIET]*12
        self.detector.matches.side_effect = (False, True)
        self.assertEqual(self.run_audio(), "matched")
        first, second = self.detector.matches.call_args_list
        self.assertEqual(first.args[0], b"".join(self.frames[:11]))
        self.assertEqual(second.args[0], b"".join(self.frames[:25]))
        self.assertEqual(self.events, [{"count": 0}])
        self.assertEqual(self.order[-1], "closed")

    def test_check_pattern_stops_on_first_complete_miss_and_does_not_consume_a_later_hit(self):
        self.frames = PHRASE*2
        self.detector.matches.side_effect = (False, True)
        result = self.command("--check-pattern", "--wake-word", "Jarvis")
        self.assertEqual(result, (0, [{"count": 0}, {"result": "missed"}]))
        self.load.assert_called_once_with("Jarvis")
        self.build.assert_called_once_with(tuple(BANK))
        self.detector.matches.assert_called_once()
        self.assertEqual(self.reads, len(PHRASE))
        self.assertEqual(self.selection, (None, None))
        self.assertEqual(self.order, ["validate", "open", "closed"])
        self.save.assert_not_called()

    def test_cli_match_returns_one_bit_and_leaves_followup_speech_unread(self):
        self.frames = PHRASE + [LOUD]*60
        self.assertEqual(self.command("--check-pattern", "--wake-word", "Jarvis"),
                         (0, [{"count": 0}, {"result": "matched"}]))
        self.load.assert_called_once_with("Jarvis")
        self.assertEqual(self.reads, 9 + 4)
        self.assertEqual(self.order, ["validate", "open", "closed"])
        self.detector.matches.assert_called_once_with(b"".join(PHRASE[:13]))
        self.save.assert_not_called()

    def test_continuous_speech_is_bounded_and_never_split_into_false_candidates(self):
        segment = audio.Segments()
        for frame in (b"", b"x", bytes(3202)):
            with self.assertRaises(ValueError):
                segment.feed(frame, fast=True)
        for _ in range(190):
            self.assertIsNone(segment.feed(LOUD, fast=True))
        self.assertLessEqual(len(segment.data), 4*16000*2)
        self.assertGreater(segment.total, len(segment.data))
        trials = [segment.feed(QUIET, fast=True) for _ in range(12)]
        self.assertEqual([x for x in trials if x is not None], [b""])
        self.assertIsNone(segment.data)
        self.frames = [LOUD]*190 + [QUIET]*12 + PHRASE
        self.assertTrue(asyncio.run(audio.wait(self.detector, self.events.append)))
        self.detector.matches.assert_called_once()
        self.assertEqual(self.reads, 190 + 12 + 9 + 4)
        self.assertEqual(self.order, ["open", "closed"])

    def test_missing_profile_or_runtime_never_opens_and_decoder_error_closes_the_stream(self):
        self.load.return_value = None
        self.assertEqual(self.run_audio(), "storage")
        self.load.side_effect = ValueError("private profile")
        self.assertEqual(self.run_audio(), "storage")
        self.basis.side_effect = ImportError("private path")
        self.assertEqual(self.run_audio(learn=True), "unavailable")
        self.source.assert_not_called()
        self.load.side_effect, self.load.return_value = None, tuple(BANK)
        self.detector.matches.side_effect = RuntimeError("private error")
        self.assertEqual(self.command("--check-pattern"), (1, [{"count": 0}, {"result": "unavailable"}]))
        self.assertEqual(self.order[-1], "closed")
        self.save.assert_not_called()

    def test_cli_rejects_alternate_or_command_in_either_mode_before_opening(self):
        for flag in ("--learn-wake", "--check-pattern"):
            self.assertEqual(self.command(flag, "--wake-word", "Jarvis", "--wake-alternate", "Jarvys"),
                             (1, [{"result": "failed"}]))
            self.assertEqual(self.command(flag, "--wake-word", "Stop"), (1, [{"result": "failed"}]))
            self.assertEqual(self.command(flag, "--mic-device", "1"), (1, [{"result": "unavailable"}]))
            with patch.object(sys, "stdin", None):
                self.assertEqual(self.command(flag, "--stdio"), (1, [{"result": "stopped"}]))
            for data, result in ((b'{"op":"test_word","word":"Jarvis","alternate":"Jarvys"}\n', "failed"),
                                 (b'{"op":"ask","text":"Open Notes"}\n', "stopped"),
                                 (b'{"op":"test_word","word":"Jarvis","command":"Open Notes"}\n', "stopped"),
                                 (b'{"op":"test_word","word":"Nova","word":"Jarvis"}\n', "stopped")):
                with packet(data):
                    self.assertEqual(self.command(flag, "--stdio"), (1, [{"result": result}]))
            for extra in (("--apply",), ("--preview",), ("--test-input",), ("--suggest-spelling", "--stdio"),
                          ("--stt", "parakeet:v3"), ("--learn-wake" if flag == "--check-pattern" else "--check-pattern",)):
                with self.assertRaises(SystemExit):
                    self.command(flag, *extra)
        self.lease.assert_not_called()
        self.load.assert_not_called()
        self.save.assert_not_called()
        self.source.assert_not_called()


if __name__ == "__main__":
    unittest.main()
