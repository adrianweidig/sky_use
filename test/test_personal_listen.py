"""Run the listening CLI and its actual wake loop with synthetic packets and no devices."""
import asyncio
from contextlib import nullcontext, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_dictate as dictate
import skyuse_listen as cli
from skydive_pipeline import live_control, live_listener, local_speech_output, voice_guard, wake_audio

MODEL = "whisper:turbo"
WORD, CUE = "Orbit", "Bereit."
NEURAL_VOICE = "Supertonic 3 F1"
GRANT = ["--activate", "--full-access", "--apply"]


class PersonalListen(unittest.TestCase):
    def setUp(self):
        self.events, self.trace = [], []
        home = self.enterContext(tempfile.TemporaryDirectory())
        roots = {key: home for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_STATE_HOME", "XDG_CONFIG_HOME")}
        self.enterContext(patch.dict(os.environ, roots, clear=True))
        self.enterContext(patch.object(Path, "home", return_value=Path(home)))
        self.enterContext(patch.object(cli, "sys", SimpleNamespace(platform="win32")))
        self.enterContext(patch.object(cli.signal, "signal"))
        self.enterContext(patch.object(cli, "microphone_lease", return_value=nullcontext()))
        self.enterContext(patch.object(voice_guard, "stop_guard", return_value=nullcontext()))
        self.foreground = self.enterContext(patch.object(voice_guard, "foreground", return_value="101.12345"))
        self.desktop = Mock(side_effect=AssertionError)
        self.execute = self.enterContext(patch.object(live_control, "execute", side_effect=AssertionError))
        self.enterContext(patch.object(cli, "emit", self.events.append))
        self.enterContext(patch.object(cli, "Listener", side_effect=self.listener))
        self.preload = Mock(side_effect=lambda _: self.trace.append("preload"))
        local = SimpleNamespace(is_local=Mock(return_value=True), problem=Mock(return_value=None), preload=self.preload)
        audio = SimpleNamespace(local_speech=local)
        self.enterContext(patch.dict(sys.modules, {
            "freefall": SimpleNamespace(audio=audio), "freefall.audio": audio,
            "skyuse": SimpleNamespace(Desktop=self.desktop), "sky": None, "sounddevice": None, "pythoncom": None,
        }))
        self.profile = self.enterContext(patch.object(wake_audio.wake_store, "load", return_value=object()))
        detector = self.enterContext(patch.object(wake_audio.wake_pattern, "Detector")).return_value
        detector.matches.side_effect = self.match
        # A packet is one synthetic phrase. Keep wake_audio.wait and its aclosing path.
        segments = self.enterContext(patch.object(wake_audio, "Segments")).return_value
        segments.feed.side_effect = lambda packet, *, fast: packet
        self.enterContext(patch.object(wake_audio.microphone, "pcm16", self.packets))
        self.read = self.enterContext(patch.object(dictate, "transcribe", side_effect=self.transcribe))
        self.handle = object()
        self.prepare = self.enterContext(patch.object(local_speech_output, "prepare_reply", return_value=self.handle))
        self.play = self.enterContext(patch.object(local_speech_output, "play_reply", side_effect=self.playback))
        self.speak = self.enterContext(patch.object(local_speech_output, "speak", return_value=True))

    def listener(self, opts, emit):
        self.worker = live_listener.Listener(opts, emit)
        return self.worker

    async def packets(self, rate):
        self.assertEqual(rate, wake_audio.RATE)
        self.assertFalse(self.worker.speech.session._active or self.worker.speech.armed)
        self.trace.append("open")
        try:
            for packet in next(self.streams):
                if packet == b"disconnect":
                    self.worker.inbox.stop("input_closed")
                    await asyncio.Future()
                yield packet
        finally:
            self.trace.append("close")

    def match(self, packet):
        if packet == b"esc":
            self.worker.inbox.stop("manual_stop")
        hit = packet in (b"hit", b"esc")
        self.trace.append("hit" if hit else "miss")
        return hit

    def playback(self, handle):
        self.trace.append("play")
        return True

    async def transcribe(self, spec):
        report, session = dictate._mic_status.get()
        self.assertEqual(spec, MODEL)
        self.assertTrue(session._active)
        if self.worker.opts.personal_wake:
            self.assertTrue(self.worker.speech.armed)
            self.assertEqual(session.wait_start, self.worker.speech.voice.wait)
            self.assertFalse(session.standby)
        self.trace.append("stt")
        report("listening")
        value = next(self.commands)
        if isinstance(value, Exception):
            raise value
        report("speech")
        report("transcribing")
        if value == "esc":
            self.worker.inbox.stop("manual_stop")
            return "Öffne TestSentinel"
        return value

    def listen(self, streams, commands, reason, *, personal=True, mode="ack", access=False, error=False,
               voice_name=""):
        self.streams, self.commands = iter(streams), iter(commands)
        args = ["--mic", "--stt", MODEL, "--lang", "de", "--wake-word", WORD,
                "--acknowledgement", CUE, "--speak", mode]
        if voice_name:
            args += ["--voice-name", voice_name]
        code = cli.main([*args, *(["--personal-wake"] if personal else []), *(GRANT if access else [])])
        final = self.events[-1]
        self.assertEqual(final["reason"], reason)
        self.assertEqual(code, int(error))
        self.assertFalse(final["mic"] or final["awaiting_command"] or final["mic_stage"])
        self.assertFalse(self.worker.speech.session._active)
        for item in (self.worker.speech.detector, self.worker.speech.reply, self.worker.speech.deadline,
                     self.worker.inbox.notify, self.worker.inbox.interrupt, self.worker.spoken_window):
            self.assertIsNone(item)
        self.assertTrue(all(event["frames"] == 0 for event in self.events))
        report = json.dumps([event for event in self.events if "draft" not in event])
        for secret in (WORD, CUE, "Sentinel"):
            self.assertNotIn(secret, report)
        self.desktop.assert_not_called()
        self.execute.assert_not_called()
        self.assertEqual(final["applied"], 0)
        return final["requests"]

    def test_only_one_command_per_match_and_spoken_stop_only_in_command_turn(self):
        task = "Schreibe TestSentinel"
        self.assertEqual(self.listen([(b"Stopp!", b"hit"), (b"miss", b"hit")], [task, "Stopp!"], "voice_stop"), 1)
        self.assertEqual(self.trace, ["open", "miss", "hit", "close", "play", "preload", "stt",
                                      "open", "miss", "hit", "close", "play", "stt"])
        self.assertEqual([e["draft"] for e in self.events if "draft" in e], [task])
        self.profile.assert_called_once_with(WORD)
        self.prepare.assert_awaited_once_with(CUE, self.worker.speech.voice, "de")
        self.assertEqual(self.play.await_args_list, [call(self.handle), call(self.handle)])
        self.speak.assert_not_awaited()
        self.preload.assert_called_once_with(MODEL)
        self.foreground.assert_not_called()

    def test_close_cancels_standby_after_misses_without_transcription_or_desktop(self):
        self.assertEqual(self.listen([(b"miss", b"Stopp!", b"disconnect")], [], "input_closed", access=True), 0)
        self.assertEqual(self.trace, ["open", "miss", "miss", "close"])
        self.play.assert_not_awaited()
        self.foreground.assert_not_called()

    def test_interrupted_preparation_does_not_skip_the_next_cue(self):
        opts = cli.arguments(["--mic", "--stt", MODEL, "--lang", "de", "--personal-wake",
                              "--wake-word", WORD, "--acknowledgement", CUE, "--speak", "ack"])
        speech = self.listener(opts, self.events.append).speech
        self.streams = iter([(b"hit",)])
        self.commands = iter(["Öffne TestSentinel"])
        self.prepare.side_effect = [asyncio.CancelledError(), self.handle]

        async def resume():
            with self.assertRaises(asyncio.CancelledError):
                await speech.hear()
            speech.clear(end=False)
            self.assertIsNone(speech.detector)
            self.assertIsNone(speech.reply)
            self.assertEqual(await speech.hear(), "Öffne TestSentinel")

        asyncio.run(resume())
        self.assertEqual(self.prepare.await_count, 2)
        self.play.assert_awaited_once_with(self.handle)
        self.speak.assert_not_awaited()
        self.assertEqual(self.trace, ["open", "hit", "close", "play", "preload", "stt"])

    def test_escape_wins_on_the_matching_packet(self):
        self.assertEqual(self.listen([(b"esc",)], [], "manual_stop", access=True), 0)
        self.assertEqual(self.trace, ["open", "hit", "close"])
        self.foreground.assert_not_called()

    def test_escape_wins_when_the_command_is_already_recognized(self):
        self.assertEqual(self.listen([(b"hit",)], ["esc"], "manual_stop", access=True), 0)
        self.assertEqual(self.trace, ["open", "hit", "close", "play", "preload", "stt"])
        self.foreground.assert_called_once_with()

    def test_missing_enrollment_does_not_fall_back_to_dictation(self):
        self.profile.return_value = None
        self.assertEqual(self.listen([], [], "wake_profile_unavailable", access=True, error=True), 0)
        self.prepare.assert_not_awaited()
        self.assertEqual(self.trace, [])
        self.foreground.assert_not_called()

    def test_failed_playback_never_arms_retries_or_acts(self):
        self.play.side_effect = None
        self.play.return_value = False
        self.assertEqual(self.listen([(b"hit",)], [], "speech_unavailable", access=True, error=True), 0)
        self.play.assert_awaited_once_with(self.handle)
        self.speak.assert_not_awaited()
        self.assertEqual(self.trace, ["open", "hit", "close"])
        self.foreground.assert_not_called()
        self.assertFalse(any(e["awaiting_command"] for e in self.events))

    def studio_speech(self):
        opts = cli.arguments(["--mic", "--stt", MODEL, "--lang", "de", "--personal-wake",
                              "--wake-word", WORD, "--acknowledgement", CUE, "--speak", "ack",
                              "--voice-name", NEURAL_VOICE])
        opts.studio_heard = True
        self.streams = iter([(b"hit",), (b"hit",)])
        self.commands = iter(["Öffne TestSentinel"])
        return self.listener(opts, self.events.append).speech

    def test_stop_during_warm_prevents_fallback_and_command_capture(self):
        speech = self.studio_speech()
        speech.live.opts.isolated_audio = True

        async def stopped(spec):
            speech.live.inbox.stop("manual_stop")
            raise OSError

        compute = Mock(render=AsyncMock(return_value=self.handle), preload=AsyncMock(side_effect=stopped))
        with patch("skydive_pipeline.speech_compute.Worker", return_value=compute):
            with self.assertRaisesRegex(cli.Halt, "^manual_stop$"):
                asyncio.run(speech.hear())
        self.assertFalse(speech.armed)
        self.preload.assert_not_called()
        self.read.assert_not_awaited()
        compute.close.assert_called_once()

    def test_stop_while_decoding_suppresses_late_studio_text(self):
        speech = self.studio_speech()
        self.commands = iter(["esc"])
        with self.assertRaisesRegex(cli.Halt, "^manual_stop$"):
            asyncio.run(speech.hear())
        self.assertFalse(any(m["event"] == "heard" for m in self.events))
        self.execute.assert_not_called()

    def test_worker_starts_after_opt_in_preloads_after_play_and_is_reused(self):
        speech = self.studio_speech()
        speech.live.opts.isolated_audio = True
        self.commands = iter(["Öffne TestSentinel", "Öffne Beispiel"])
        compute = Mock(render=AsyncMock(return_value=self.handle),
                       preload=AsyncMock(side_effect=lambda _: self.trace.append("warm")))

        async def turns():
            self.assertEqual(await speech.hear(), "Öffne TestSentinel")
            self.assertIs(speech.session.worker, compute)
            self.assertEqual(await speech.hear(), "Öffne Beispiel")
            speech.clear()
            self.assertIsNone(speech.session.worker)

        with patch("skydive_pipeline.speech_compute.Worker", return_value=compute) as start:
            asyncio.run(turns())
        self.assertEqual(self.trace, ["open", "hit", "close", "play", "warm", "stt",
                                      "open", "hit", "close", "play", "stt"])
        start.assert_called_once()
        compute.render.assert_awaited_once()
        compute.preload.assert_awaited_once_with(MODEL)
        compute.close.assert_called_once()
        self.preload.assert_not_called()
        self.execute.assert_not_called()

    def test_worker_loss_discards_recording_and_waits_for_a_new_match(self):
        speech = self.studio_speech()
        speech.live.opts.isolated_audio = True
        compute = Mock(render=AsyncMock(return_value=self.handle), preload=AsyncMock())
        self.commands = iter(["Öffne TestSentinel"])

        async def interrupted(spec):
            compute.process = None
            raise dictate.DictationError("dictation_failed")

        async def turns():
            self.read.side_effect = interrupted
            self.assertIsNone(await speech.hear())
            self.assertFalse(speech.armed)
            self.assertIsNone(speech.worker)
            self.assertIsNone(speech.session.worker)
            self.assertFalse(any(m["event"] == "heard" for m in self.events))
            self.assertIn("rearm_required", [m.get("code") for m in self.events])
            self.assertEqual(self.trace, ["open", "hit", "close", "play"])
            self.read.side_effect = self.transcribe
            self.assertEqual(await speech.hear(), "Öffne TestSentinel")
            speech.clear()

        with patch("skydive_pipeline.speech_compute.Worker", return_value=compute) as start:
            asyncio.run(turns())
        start.assert_called_once()
        self.assertEqual(self.trace.count("hit"), 2)
        self.assertEqual(sum(m["event"] == "heard" for m in self.events), 1)
        self.execute.assert_not_called()

    def test_studio_cold_wake_listens_during_synthesis_and_waits_for_cue(self):
        speech = self.studio_speech()

        async def warming(*args):
            await asyncio.sleep(0)
            self.assertEqual(self.trace, ["open", "hit", "close"])
            self.preload.assert_not_called()
            self.read.assert_not_awaited()
            return self.handle

        self.prepare.side_effect = warming
        self.assertEqual(asyncio.run(speech.hear()), "Öffne TestSentinel")
        self.assertEqual(self.trace, ["open", "hit", "close", "play", "preload", "stt"])
        self.assertEqual([e["event"] for e in self.events].count("heard"), 1)
        self.foreground.assert_not_called()

    def test_studio_failed_ack_discards_turn_and_demands_new_wake(self):
        speech = self.studio_speech()
        self.play.side_effect = [False, True]

        async def retry():
            self.assertIsNone(await speech.hear())
            self.assertEqual(speech.notice, "speech_unavailable")
            self.assertFalse(speech.armed)
            self.assertEqual(self.play.await_count, 1)
            self.preload.assert_not_called()
            self.read.assert_not_awaited()
            self.foreground.assert_not_called()
            self.assertEqual(await speech.hear(), "Öffne TestSentinel")

        asyncio.run(retry())
        self.assertEqual([e["event"] for e in self.events].count("wake_match"), 2)
        self.assertEqual(self.trace, ["open", "hit", "close"] * 2 + ["preload", "stt"])
        self.assertEqual(self.play.await_count, 2)
        self.execute.assert_not_called()

    def test_studio_synthesis_failure_uses_one_short_signal_before_stt(self):
        from skydive_pipeline import speech_cache
        speech = self.studio_speech()
        self.prepare.return_value = None
        # No physical playback or permanent standby in this simulation.
        with patch.object(local_speech_output, "ready_reply", side_effect=lambda reply: nullcontext(reply)):
            self.assertEqual(asyncio.run(speech.hear()), "Öffne TestSentinel")
        (cue,) = self.play.await_args.args
        self.assertIsInstance(cue, speech_cache.Reply)
        self.assertEqual(len(cue.pcm), 2 * cue.rate * 120 // 1000)
        self.assertTrue(any(cue.pcm))
        self.assertEqual(self.play.await_count, 1)
        self.assertTrue(any(e.get("voice_notice") == "output_fallback"
                            and e.get("awaiting_command") for e in self.events))
        self.assertEqual(self.trace, ["open", "hit", "close", "play", "preload", "stt"])

    def test_studio_stop_while_priming_closes_early_capture(self):
        speech = self.studio_speech()
        self.streams = iter([(b"disconnect",)])

        async def warming(*args):
            await asyncio.sleep(0)
            self.assertEqual(self.trace, ["open"])
            raise asyncio.CancelledError

        self.prepare.side_effect = warming
        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(speech.hear())
        self.assertEqual(self.trace, ["open", "close"])
        self.assertIsNone(speech.detector)
        self.play.assert_not_awaited()
        self.preload.assert_not_called()
        self.read.assert_not_awaited()

    def test_unavailable_cache_uses_the_same_cue_once(self):
        self.prepare.return_value = None
        self.assertEqual(self.listen([(b"hit",)], ["Stopp!"], "voice_stop"), 0)
        self.play.assert_not_awaited()
        self.speak.assert_awaited_once_with(CUE, self.worker.speech.voice, "de")

    def test_missing_neural_cue_fails_before_listening_without_system_fallback(self):
        self.prepare.return_value = None
        self.assertEqual(self.listen([], [], "speech_unavailable", voice_name=NEURAL_VOICE,
                                     access=True, error=True), 0)
        self.prepare.assert_awaited_once_with(CUE, self.worker.speech.voice, "de")
        self.assertEqual(self.worker.speech.voice.name, NEURAL_VOICE)
        self.assertIn("warming", [e["mic_stage"] for e in self.events])
        self.assertFalse(any(e["mic"] or e["awaiting_command"] for e in self.events))
        self.assertEqual(self.trace, [])
        self.play.assert_not_awaited()
        self.speak.assert_not_awaited()
        self.preload.assert_not_called()
        self.read.assert_not_awaited()
        self.foreground.assert_not_called()

    def test_neural_cue_warms_before_opening_and_plays_once_before_command(self):
        def prepare(text, voice, ui):
            self.trace.append(self.worker.speech.stage)
            return self.handle

        self.prepare.side_effect = prepare
        task = "Schreibe TestSentinel"
        self.assertEqual(self.listen([(b"hit",), (b"disconnect",)], [task], "input_closed",
                                     voice_name=NEURAL_VOICE), 1)
        self.assertEqual(self.trace, ["warming", "open", "hit", "close", "play", "preload", "stt", "open", "close"])
        stages = [e["mic_stage"] for e in self.events]
        start = stages.index("warming")
        self.assertEqual(stages[start:start + 4], ["warming", "opening", "listening", "speaking"])
        self.assertEqual([e["draft"] for e in self.events if "draft" in e], [task])
        self.prepare.assert_awaited_once_with(CUE, self.worker.speech.voice, "de")
        self.play.assert_awaited_once_with(self.handle)
        self.speak.assert_not_awaited()
        self.read.assert_awaited_once_with(MODEL)

    def test_off_skips_cue_but_preserves_the_acoustic_gate(self):
        self.assertEqual(self.listen([(b"miss", b"hit"), (b"disconnect",)], ["TestSentinel"],
                                     "input_closed", mode="off"), 1)
        self.assertEqual(self.trace, ["open", "miss", "hit", "close", "preload", "stt", "open", "close"])
        self.prepare.assert_not_awaited()
        self.play.assert_not_awaited()
        self.speak.assert_not_awaited()

    def test_echo_timeout_and_repeated_wake_consume_their_one_attempt(self):
        commands = ["Bereit!", dictate.DictationError("dictation_timeout"), WORD]
        self.assertEqual(self.listen([(b"hit",)] * 3 + [(b"disconnect",)], commands, "input_closed"), 0)
        self.assertEqual(self.read.await_count, 3)
        self.assertEqual(self.play.await_count, 3)
        self.assertEqual(self.trace.count("close"), 4)
        notices = {e["voice_notice"] for e in self.events}
        self.assertTrue({"echo_ignored", "command_expired"} <= notices)

    def test_ordinary_mode_preloads_immediately_without_a_profile(self):
        self.assertEqual(self.listen([], ["Stopp!"], "voice_stop", personal=False), 0)
        self.assertEqual(self.trace, ["preload", "stt"])
        self.preload.assert_called_once_with(MODEL)
        self.profile.assert_not_called()
        self.prepare.assert_not_awaited()

    def test_personal_mode_rejects_an_alternate_spelling(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
            cli.arguments(["--mic", "--personal-wake", "--wake-word", WORD, "--wake-alternate", "Orbyt"])
        self.assertEqual(exc.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
