"""Synthetic local speech for a dedicated question reader. No devices or models."""
from array import array
import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
import skyuse_dictate as dictate
from skydive_pipeline.live_speech import Speech


def packet(level):
    return array("h", [level] * 480).tobytes()


class ReaderSpeech(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from freefall.audio import local_speech
        except ModuleNotFoundError as e:
            self.skipTest("Missing speech dependency " + e.name)
        self.enterContext(patch.object(local_speech, "problem", return_value=None))
        self.enterContext(patch.object(dictate, "speech_settings", return_value=("auto", ())))
        self.enterContext(patch.object(dictate.voice_words, "read", return_value=()))
        engine = self.enterContext(patch.object(local_speech, "LocalTranscription")).return_value
        self.recognize = engine.transcribe = AsyncMock()
        self.stages = []

    async def turn(self, *, extra=(), arm=True, reader=True, stt="parakeet:v3", partial=None):
        self.stages.clear()
        self.sent = 0

        async def packets(rate):
            self.assertEqual(rate, 16000)
            try:
                for level in ([0] * 4 + [3500] * 9 + [0] * 20 + list(extra) + [0] * 33):
                    await asyncio.sleep(0)
                    self.sent += 1
                    yield packet(level)
            finally:
                self.stages.append("closed")

        session = dictate.MicrophoneSession()
        session.wait_start = 12 if arm else None
        with (patch.object(dictate, "pcm16", packets),
              dictate.microphone_status(self.stages.append, session=session)):
            return await dictate.transcribe(stt, reader_question=reader, on_partial=partial)

    async def test_complete_label_is_ready_when_end_gate_closes_once(self):
        async def recognize(audio, rate):
            self.stages.append("decode")
            return "Wo ist Speichern?"

        self.recognize.side_effect = recognize
        self.assertEqual(await self.turn(), "Wo ist Speichern?")
        self.recognize.assert_awaited_once()
        self.assertLess(self.stages.index("decode"), self.stages.index("closed"))
        self.assertEqual(self.stages[-2:], ["closed", "transcribing"])
        self.assertEqual(self.sent, 4 + 9 + 29)  # 29 x 30 ms, unchanged final silence

    async def test_spoken_revision_and_soft_ending_require_full_audio(self):
        for level in (3000, 130):  # second value is below the gate but above the quiet floor
            with self.subTest(level=level):
                self.recognize.reset_mock()
                self.recognize.side_effect = ["Is Saved visible?", "Is Draft visible?"]
                self.assertEqual(await self.turn(extra=[level] * 4), "Is Draft visible?")
                self.assertEqual(self.recognize.await_count, 2)
                self.assertIn(packet(level), self.recognize.await_args.args[0])

    async def test_question_does_not_hide_a_later_stop(self):
        self.recognize.side_effect = ["Is Saved visible?", "Stop"]
        with self.assertRaisesRegex(dictate.DictationError, "dictation_cancelled"):
            await self.turn(extra=[3000] * 6)
        self.assertEqual(self.recognize.await_count, 2)

    async def test_incomplete_action_stop_and_failed_drafts_cannot_be_used(self):
        for first in ("Wo ist?", "Show Save then click Delete.", "Click OK", "Stop", "", RuntimeError()):
            with self.subTest(first=first):
                self.recognize.reset_mock()
                self.recognize.side_effect = [first, "Where is Draft?"]
                self.assertEqual(await self.turn(), "Where is Draft?")
                self.assertEqual(self.recognize.await_count, 2)

    async def test_wake_listening_regular_input_and_other_engines_keep_full_recognition(self):
        async def recognize(*args):
            self.assertIn("closed", self.stages)
            return "Where is Draft?"

        self.recognize.side_effect = recognize
        for kwargs in (dict(arm=False), dict(reader=False), dict(stt="whisper:small")):
            with self.subTest(kwargs=kwargs):
                self.recognize.reset_mock()
                self.assertEqual(await self.turn(**kwargs), "Where is Draft?")
                self.recognize.assert_awaited_once()

    async def test_prepared_actions_still_require_independent_full_recognition(self):
        self.recognize.side_effect = ["Where is Saved?", "Where is Draft?"]
        observed = []
        self.assertEqual(await self.turn(partial=observed.append), "Where is Draft?")
        self.assertEqual(observed, ["Where is Saved?", None])
        self.assertEqual(self.recognize.await_count, 2)

    async def test_late_decoder_does_not_replace_the_final_audio(self):
        cancelled = asyncio.Event()
        async def late(pcm, rate):
            if self.recognize.await_count == 1:
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            return "Where is Draft?"

        self.recognize.side_effect = late
        self.assertEqual(await asyncio.wait_for(self.turn(), 2), "Where is Draft?")
        # Cancellation is delivered on the next loop turn.
        await asyncio.wait_for(cancelled.wait(), 2)
        self.assertEqual(self.recognize.await_count, 2)

    async def test_cancelling_a_turn_never_finishes_a_question(self):
        started, stopped = asyncio.Event(), asyncio.Event()

        async def pending(pcm, rate):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        self.recognize.side_effect = pending
        task = asyncio.create_task(self.turn())
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(stopped.wait(), 2)
        self.recognize.assert_awaited_once()
        self.assertNotIn("transcribing", self.stages)

    async def test_only_armed_reader_requests_overlap(self):
        opts = SimpleNamespace(mic=True, stt="parakeet:v3", wake_word="Example",
                               speak="off", command_seconds=12, lang="en")
        for reader in (True, False):
            with self.subTest(reader=reader):
                speech = Speech(SimpleNamespace(opts=opts, reader=reader, announce=Mock(), check=Mock()))
                with patch.object(dictate, "transcribe", side_effect=["Example", "Is Saved visible?"]) as stt:
                    self.assertEqual(await speech.hear(), "Is Saved visible?")
                self.assertEqual([call.kwargs for call in stt.await_args_list],
                                 [{}, {"reader_question": True} if reader else {}])


if __name__ == "__main__":
    unittest.main()
