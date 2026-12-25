"""Silent SAPI and output doubles. No devices, profiles or subprocesses."""
from array import array
import asyncio
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import local_speech_output as speech, speech_cache as cache
from skydive_pipeline.live_voice import Voice


class Stop(Exception):
    pass


class Abort(Exception):
    pass


class Cache(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.samples = array("h", [0] * 800 + [-5, 800, -990, 1, 0])
        self.stream = SimpleNamespace(_oleobj_=object(), GetData=Mock(return_value=memoryview(self.samples)))
        self.speaker = Mock()
        self.speaker.WaitUntilDone.return_value = True
        self.tokens = [Mock(), Mock()]
        for token, name, lang in zip(self.tokens, ("First", "Second"), ("409", "407")):
            token.GetDescription.return_value = name
            token.GetAttribute.return_value = lang
        self.speaker.GetVoices.return_value = SimpleNamespace(Count=2, Item=self.tokens.__getitem__)
        self.dispatch = Mock(side_effect={
            "SAPI.SpVoice": self.speaker, "SAPI.SpMemoryStream": self.stream,
            "SAPI.SpAudioFormat": SimpleNamespace(),
        }.__getitem__)
        client = SimpleNamespace(Dispatch=self.dispatch)
        self.com = Mock()
        self.sd = SimpleNamespace(RawOutputStream=Mock(), CallbackStop=Stop, CallbackAbort=Abort)
        self.sink = self.sd.RawOutputStream.return_value
        self.enterContext(patch.dict(sys.modules, {
            "win32com": SimpleNamespace(client=client), "win32com.client": client,
            "pythoncom": self.com, "sounddevice": self.sd,
        }))
        self.enterContext(patch.object(speech.sys, "platform", "win32"))
        self.start = self.enterContext(patch.object(speech.subprocess, "Popen", side_effect=AssertionError))

    def tearDown(self):
        self.start.assert_not_called()
        self.assertFalse(speech._PLAYING.locked())

    async def test_memory_only_settings_and_replay_without_re_synthesis(self):
        def verify(*_):
            self.assertIs(self.speaker.AudioOutputStream, self.stream)
            self.assertFalse(self.speaker.AllowAudioOutputFormatChangesOnNextSet)
            self.assertEqual(self.stream.Format.Type, 22)
            self.assertIs(self.speaker.Voice, self.tokens[0])
            self.assertEqual((self.speaker.Rate, self.speaker.Volume), (-2, 63))

        self.speaker.Speak.side_effect = verify
        handle = await speech.prepare_reply("Ready.", Voice(name="First", rate=-2, volume=63))
        self.assertIsInstance(handle, cache.Reply)
        self.assertEqual(handle.pcm, self.samples[-225:].tobytes())
        self.assertNotIn("Ready", repr(handle))
        self.samples[-4] = 0
        self.assertNotEqual(handle.pcm, self.samples[-225:].tobytes())
        self.sd.RawOutputStream.assert_not_called()
        self.com.CoUninitialize.assert_called_once()

        def play():
            opts = self.sd.RawOutputStream.call_args.kwargs
            self.assertEqual((opts["samplerate"], opts["channels"], opts["dtype"]), (22050, 1, "int16"))
            self.assertEqual(opts["latency"], "low")
            self.assertTrue(opts["prime_output_buffers_using_stream_callback"])
            status = SimpleNamespace(output_underflow=False)
            first, last = bytearray(256), bytearray(256)
            opts["callback"](first, 128, None, status)
            with self.assertRaises(Stop):
                opts["callback"](last, 128, None, status)
            self.assertEqual(first + last, handle.pcm.ljust(512, b"\0"))
            opts["finished_callback"]()

        self.sink.start.side_effect = play
        for _ in range(2):
            self.assertTrue(await speech.play_reply(handle))
        self.speaker.Speak.assert_called_once_with("Ready.", 17)
        self.assertEqual(self.sink.close.call_count, 2)
        self.sink.abort.assert_not_called()

    async def test_prepared_reply_trims_only_trailing_zeroes_after_the_last_quiet_sample(self):
        # A long internal pause and the last quiet consonant belong to the reply.
        spoken = array("h", [720, -730] + [0] * 12000 + [18, -9, 1])
        raw = spoken + array("h", [0] * 14500)
        self.stream.GetData.return_value = memoryview(raw)
        handle = await speech.prepare_reply("Ready.", Voice(name="First"))
        self.assertEqual(handle.pcm, spoken.tobytes() + bytes(2 * (22050 // 100)))
        self.assertEqual(raw[-14501], 1)
        self.sd.RawOutputStream.assert_not_called()

    async def test_unsupported_or_rejected_requests_do_not_fall_back_here(self):
        for text, voice in [("Ready.", Voice(mode="off")), ("<speak>Hi</speak>", Voice()), ("", Voice())]:
            self.assertIsNone(await speech.prepare_reply(text, voice))
        with patch.object(speech.sys, "platform", "linux"):
            self.assertIsNone(await speech.prepare_reply("Ready.", Voice()))
            self.assertFalse(await speech.play_reply(cache.Reply(b"xx")))
        with patch.dict(sys.modules, {"sounddevice": None}):
            self.assertIsNone(await speech.prepare_reply("Ready.", Voice()))
        self.dispatch.assert_not_called()
        self.assertIsNone(await speech.prepare_reply("Ready.", Voice(name="Unregistered")))
        self.assertFalse(await speech.play_reply(None))
        self.assertFalse(await speech.play_reply(b"not a handle"))
        self.speaker.Speak.assert_not_called()
        self.sd.RawOutputStream.assert_not_called()

    async def test_redirect_mismatch_fails_before_speak(self):
        redirected = SimpleNamespace(_oleobj_=object(), Format=SimpleNamespace(Type=22))
        with patch.object(type(self.speaker), "AudioOutputStream",
                          property(lambda _: redirected, lambda *_: None), create=True):
            self.assertIsNone(await speech.prepare_reply("Ready.", Voice()))
        self.speaker.Speak.assert_not_called()
        self.stream.GetData.assert_not_called()
        self.sd.RawOutputStream.assert_not_called()

    async def test_silence_malformed_and_oversized_data_are_unavailable(self):
        with patch.object(speech, "_TIMEOUT", 1):
            for data in (b"", b"\xff", b"\0" * 800, b"\xff\x01" * 22051):
                self.stream.GetData.return_value = data
                self.assertIsNone(await speech.prepare_reply("Ready.", Voice()))
        self.assertIs(self.speaker.Voice, self.tokens[1])
        self.stream.GetData.return_value = b"\x7f\0\0\0"
        self.assertEqual((await speech.prepare_reply("Ready.", Voice())).pcm, b"\x7f\0\0\0")
        self.sd.RawOutputStream.assert_not_called()

    async def cancel_busy(self, task, started, workers):
        self.assertTrue(await asyncio.to_thread(started.wait, 1))
        self.assertFalse(await speech.speak("Another.", Voice()))
        self.assertFalse(await speech.play_reply(cache.Reply(b"xx")))
        self.assertIsNone(await speech.prepare_reply("Another.", Voice()))
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        workers[0].join(.2)
        self.assertFalse(workers[0].is_alive())

    async def test_cancel_preparation_purges_only_memory_and_unlocks(self):
        started, workers = threading.Event(), []

        def wait(ms):
            if not workers:
                workers.append(threading.current_thread())
                started.set()
            return ms == 200 or threading.Event().wait(.01)

        self.speaker.WaitUntilDone.side_effect = wait
        task = asyncio.create_task(speech.prepare_reply("Ready.", Voice()))
        await self.cancel_busy(task, started, workers)
        self.assertEqual(self.speaker.Speak.call_args_list, [call("Ready.", 17), call("", 19)])
        self.stream.GetData.assert_not_called()
        self.com.CoUninitialize.assert_called_once()
        self.sd.RawOutputStream.assert_not_called()

    async def test_cancel_playback_aborts_and_closes_its_only_stream(self):
        started, workers = threading.Event(), []

        def start():
            workers.append(threading.current_thread())
            started.set()

        self.sink.start.side_effect = start
        self.sink.abort.side_effect = OSError
        task = asyncio.create_task(speech.play_reply(cache.Reply(self.samples.tobytes())))
        await self.cancel_busy(task, started, workers)
        self.sink.abort.assert_called_once()
        self.sink.close.assert_called_once()
        self.dispatch.assert_not_called()

    async def test_incomplete_playback_failure_and_deadline_have_no_retry(self):
        handle = cache.Reply(self.samples.tobytes())

        def underflow():
            opts = self.sd.RawOutputStream.call_args.kwargs
            buffer = bytearray(b"xxxx")
            with self.assertRaises(Abort):
                opts["callback"](buffer, 2, None, SimpleNamespace(output_underflow=True))
            self.assertEqual(buffer, b"\0" * 4)
            opts["finished_callback"]()

        self.sink.start.side_effect = underflow
        self.assertFalse(await speech.play_reply(handle))
        self.sink.start.side_effect = OSError
        self.assertFalse(await speech.play_reply(handle))
        with patch.object(speech, "_TIMEOUT", 0):
            self.assertFalse(await speech.play_reply(handle))
        self.assertEqual(self.sink.close.call_count, 3)
        self.assertEqual(self.sink.start.call_count, 2)
        self.dispatch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
