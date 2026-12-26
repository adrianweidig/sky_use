"""Silent callback pump for the temporary Windows wake reply stream."""
import asyncio
from pathlib import Path
import sys
import threading
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import audio_route, local_speech_output as speech, speech_cache, standby_output


class Stop(Exception):
    pass


class Abort(Exception):
    pass


class Standby(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.reply = speech_cache.Reply(b"\x48\x01" * 300)
        self.sink = Mock(active=True)
        self.halt, self.warm, self.first = threading.Event(), threading.Event(), threading.Event()
        self.freeze, self.lost = threading.Event(), threading.Event()
        self.underflow = self.allowed = self.pause = False
        self.frames, self.errors = [], []
        self.stream = Mock(return_value=self.sink)
        self.driver = threading.Thread(target=self.pump, daemon=True)
        self.sink.start.side_effect = self.driver.start
        self.sink.abort.side_effect = self.sink.close.side_effect = self.halt.set
        sd = SimpleNamespace(RawOutputStream=self.stream, CallbackStop=Stop, CallbackAbort=Abort)
        self.enterContext(patch.dict(sys.modules, {"sounddevice": sd}))
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.route = self.enterContext(patch.object(audio_route, "output_options",
                                                    return_value=dict(device=3, extra_settings=object())))

    def tearDown(self):
        self.halt.set()
        if self.driver.ident is not None:
            self.driver.join(1)
            self.assertFalse(self.driver.is_alive())
        self.assertFalse(self.errors)
        self.assertFalse(speech._PLAYING.locked())

    def pump(self):
        opts = self.stream.call_args.kwargs
        audible = False
        try:
            while not self.halt.wait(.006):
                if self.lost.is_set():
                    break
                if self.freeze.is_set():
                    continue
                out = bytearray(b"?" * 256)
                status = SimpleNamespace(output_underflow=audible and self.underflow)
                try:
                    opts["callback"](out, 128, None, status)
                except (Stop, Abort):
                    break
                finally:
                    if any(out):
                        audible = True
                        if self.pause:
                            self.freeze.set()
                            self.first.set()
                        if not self.allowed:
                            self.errors.append("audio before release")
                    self.frames.append(bytes(out))
                if len(self.frames) == 5:
                    self.warm.set()
            else:
                return
            self.sink.active = False
            opts["finished_callback"]()
        except Exception as exc:
            self.errors.append(exc)

    async def match(self, value):
        self.assertTrue(await asyncio.to_thread(self.warm.wait, 1))
        self.assertTrue(speech._PLAYING.locked())
        self.assertFalse(any(map(any, self.frames)))
        return value

    async def test_only_the_matched_reply_plays_once_on_the_same_stream(self):
        reply = speech_cache.Reply(self.reply.pcm, 44100)
        async with speech.ready_reply(reply) as handle:
            self.assertTrue(await speech.listen_with_reply(handle, self.match, True))
            self.assertFalse(await speech.play_reply(self.reply))
            self.allowed = True
            self.assertTrue(await asyncio.wait_for(speech.play_reply(handle), 2))
            self.assertFalse(await speech.play_reply(handle))
        self.stream.assert_called_once()
        self.assertEqual(self.stream.call_args.kwargs["device"], 3)
        self.assertEqual(self.stream.call_args.kwargs["samplerate"], 44100)
        self.assertEqual(b"".join(frame for frame in self.frames if any(frame)), self.reply.pcm.ljust(768, b"\0"))
        self.sink.close.assert_called_once()

    async def test_miss_closes_without_playing(self):
        async with speech.ready_reply(self.reply) as handle:
            self.assertFalse(await speech.listen_with_reply(handle, self.match, False))
        self.sink.close.assert_called_once()
        self.assertFalse(any(map(any, self.frames)))

    async def test_cancel_stalled_standby_also_closes_the_listener(self):
        waiting, closed = asyncio.Event(), asyncio.Event()

        async def hold():
            await self.match(True)
            self.freeze.set()
            waiting.set()
            try:
                await asyncio.Future()
            finally:
                closed.set()

        async def listen():
            async with speech.ready_reply(self.reply) as handle:
                await speech.listen_with_reply(handle, hold)

        task = asyncio.create_task(listen())
        try:
            await asyncio.wait_for(waiting.wait(), 2)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
        self.assertTrue(closed.is_set())
        self.sink.close.assert_called_once()

    async def test_output_device_loss_cancels_pending_match(self):
        closed = asyncio.Event()

        async def lose_device():
            await self.match(True)
            self.lost.set()
            try:
                await asyncio.Future()
            finally:
                closed.set()

        with self.assertRaises(standby_output.Unavailable):
            async with asyncio.timeout(2), speech.ready_reply(self.reply) as handle:
                await speech.listen_with_reply(handle, lose_device)
        self.assertTrue(closed.is_set())
        self.sink.close.assert_called_once()

    async def test_stalled_callbacks_expire_even_without_finished_notification(self):
        async with asyncio.timeout(2), speech.ready_reply(self.reply) as handle:
            await self.match(True)
            self.freeze.set()
            with patch.object(speech_cache, "monotonic", return_value=monotonic() + 5):
                with self.assertRaises(standby_output.Unavailable):
                    await speech.listen_with_reply(handle, asyncio.sleep, 30)
        self.sink.abort.assert_called_once()
        self.sink.close.assert_called_once()

    async def test_underflow_after_first_audible_frame_fails_without_retry(self):
        from skydive_pipeline import audio_health
        faults = []
        self.enterContext(audio_health.reporting(faults.append))
        self.underflow = True
        async with speech.ready_reply(self.reply) as handle:
            self.assertTrue(await speech.listen_with_reply(handle, self.match, True))
            self.allowed = True
            self.assertFalse(await asyncio.wait_for(speech.play_reply(handle), 2))
            self.assertFalse(await speech.play_reply(handle))
        self.assertEqual([frame for frame in self.frames if any(frame)], [self.reply.pcm[:256]])
        self.assertEqual(faults, ["output_underflow"])
        self.stream.assert_called_once()
        self.sink.close.assert_called_once()

    async def test_cancel_during_cue_aborts_without_the_rest_or_replay(self):
        self.pause = True
        async with speech.ready_reply(self.reply) as handle:
            self.assertTrue(await speech.listen_with_reply(handle, self.match, True))
            self.allowed = True
            task = asyncio.create_task(speech.play_reply(handle))
            self.assertTrue(await asyncio.to_thread(self.first.wait, 1))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
            self.assertFalse(await speech.play_reply(handle))
        self.assertEqual([frame for frame in self.frames if any(frame)], [self.reply.pcm[:256]])
        self.sink.abort.assert_called_once()
        self.sink.close.assert_called_once()

    async def test_busy_or_failed_start_never_enters_standby(self):
        with speech._PLAYING, self.assertRaises(standby_output.Unavailable):
            async with speech.ready_reply(self.reply):
                self.fail("another output owns the lock")
        self.stream.assert_not_called()
        self.sink.start.side_effect = OSError
        with self.assertRaises(standby_output.Unavailable):
            async with speech.ready_reply(self.reply):
                self.fail("no output")
        self.sink.close.assert_called_once()

    async def test_unsupported_handles_and_routes_do_not_open_streams(self):
        for platform, reply, route in (("win32", None, {"device": 3}), ("linux", self.reply, {"device": 3}),
                                       ("win32", self.reply, {})):
            self.route.return_value = route
            with patch.object(sys, "platform", platform):
                async with speech.ready_reply(reply) as handle:
                    self.assertIs(handle, reply)
                    self.assertTrue(await speech.listen_with_reply(handle, asyncio.sleep, 0, True))
        self.stream.assert_not_called()


if __name__ == "__main__":
    unittest.main()
