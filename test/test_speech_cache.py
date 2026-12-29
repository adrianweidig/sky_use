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
from skydive_pipeline import audio_route, local_speech_output as speech, speech_cache as cache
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
        self.assertEqual(handle.rate, 22050)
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
        with patch.dict(sys.modules, {"sounddevice": None}):
            self.assertIsNone(await speech.prepare_reply("Ready.", Voice()))
        self.dispatch.assert_not_called()
        self.assertIsNone(await speech.prepare_reply("Ready.", Voice(name="Unregistered")))
        self.assertFalse(await speech.play_reply(None))
        self.assertFalse(await speech.play_reply(b"not a handle"))
        self.speaker.Speak.assert_not_called()
        self.sd.RawOutputStream.assert_not_called()

    def test_native_44100_pcm_on_each_platform_and_rejected_wasapi_format(self):
        pcm = array("h", [-32768, -1, 0, 1, 32767] * 8820).tobytes()  # exactly one second
        reply = cache.Reply(pcm, rate=44100)

        def play():
            opts = self.sd.RawOutputStream.call_args.kwargs
            self.assertEqual((opts["samplerate"], opts["channels"], opts["dtype"]), (44100, 1, "int16"))
            self.assertNotIn("device", opts)
            self.assertNotIn("extra_settings", opts)
            out = bytearray(len(pcm) + 2)
            with self.assertRaises(Stop):
                opts["callback"](out, 44101, None, SimpleNamespace(output_underflow=False))
            self.assertEqual(out, pcm + b"\0\0")
            opts["finished_callback"]()

        self.sink.start.side_effect = play
        for platform in ("linux", "darwin"):
            with self.subTest(platform=platform), patch.object(sys, "platform", platform):
                self.assertTrue(cache.play(reply, threading.Event(), 1))
        self.sd.WasapiSettings = Mock()
        self.sd.check_output_settings = Mock(side_effect=OSError)
        with patch.object(audio_route, "shared_default", return_value={"index": 3}):
            self.assertTrue(cache.play(reply, threading.Event(), 1))
        self.sd.check_output_settings.assert_called_once_with(
            device=3, extra_settings=self.sd.WasapiSettings.return_value, samplerate=44100, channels=1, dtype="int16")
        self.assertEqual(self.sd.RawOutputStream.call_count, 3)
        self.assertEqual(self.sink.close.call_count, 3)
        self.dispatch.assert_not_called()

    def test_invalid_cached_pcm_is_rejected_before_selecting_a_device(self):
        with patch.object(audio_route, "output_options") as route:
            for rate in (0, -1, 16000, 44100.0, 48000, True, "44100"):
                self.assertFalse(cache.play(cache.Reply(b"xx", rate), threading.Event(), 1))
            for rate in (22050, 44100):
                for pcm in (b"", b"\0\0", b"xyz", bytearray(b"xx"), b"xx" * (rate + 1)):
                    self.assertFalse(cache.play(cache.Reply(pcm, rate), threading.Event(), 1))
            route.assert_not_called()
        self.sd.RawOutputStream.assert_not_called()

    async def test_headphone_output_preserves_every_sample_and_drains_in_the_same_stream(self):
        self.sd.query_devices = Mock(return_value={"name":"Kopfhörer (Testgerät)"})
        reply = cache.Reply(b"\x32\x01" * 29022, 44100)
        sent = bytearray()

        def run():
            opts = self.sd.RawOutputStream.call_args.kwargs
            self.assertEqual(opts["latency"], .04)
            for _ in range(500):
                out = bytearray(1024)
                try:
                    opts["callback"](out, 512, None, SimpleNamespace(output_underflow=False))
                except Stop:
                    sent.extend(out)
                    opts["finished_callback"]()
                    return
                sent.extend(out)
            self.fail("stream never drained")

        self.sink.start.side_effect = run
        self.assertTrue(await speech.play_reply(reply))
        prefix = (reply.rate * 650 // 1000) * 2
        self.assertEqual(sent[:prefix], bytes(prefix))
        self.assertEqual(sent[prefix:prefix+len(reply.pcm)], reply.pcm)
        tail = sent[prefix+len(reply.pcm):]
        self.assertGreaterEqual(len(tail), reply.rate)
        self.assertFalse(any(tail))
        self.sink.close.assert_called_once()
        self.sink.abort.assert_not_called()

    def test_44100_timeout_uses_the_duration_at_the_actual_rate(self):
        reply = cache.Reply(b"xx" * 44100, 44100)
        # One second of audio plus two seconds' driver grace.
        with patch.object(cache, "monotonic", side_effect=[0, 0, 3.01]):
            self.assertFalse(cache.play(reply, threading.Event(), 25))
        self.sink.abort.assert_called_once()
        self.sink.close.assert_called_once()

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
        task = asyncio.create_task(speech.play_reply(cache.Reply(self.samples.tobytes(), 44100)))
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
        self.assertEqual(self.sink.close.call_count, 2)
        self.assertEqual(self.sink.start.call_count, 2)
        self.dispatch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
