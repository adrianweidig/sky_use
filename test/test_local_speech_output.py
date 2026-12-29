"""Silent system voice doubles. No COM instance, executable, audio or file access."""
import asyncio
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import local_speech_output as speech
from skydive_pipeline.live_voice import Voice


class Output(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.com = MagicMock()
        self.speaker, self.wav = MagicMock(), MagicMock()
        self.dispatch = MagicMock(side_effect=lambda key: {
            "SAPI.SpVoice": self.speaker, "SAPI.SpFileStream": self.wav,
        }[key])
        client = SimpleNamespace(Dispatch=self.dispatch)
        self.enterContext(patch.dict(sys.modules, {
            "pythoncom": self.com, "win32com": SimpleNamespace(client=client), "win32com.client": client,
        }))
        self.run = self.enterContext(patch.object(speech.subprocess, "run"))
        self.start = self.enterContext(patch.object(speech.subprocess, "Popen"))
        self.which = self.enterContext(patch.object(speech.shutil, "which"))
        self.enterContext(patch.object(speech.sys, "platform", "win32"))
        self.tokens = []
        for name, lang in (("Voice A", "409"), ("Bad", "invalid"), ("Voice B", "407;809")):
            token = MagicMock()
            token.GetDescription.return_value = name
            token.GetAttribute.return_value = lang
            self.tokens.append(token)
        self.speaker.GetVoices.return_value = SimpleNamespace(Count=3, Item=self.tokens.__getitem__)
        self.speaker.WaitUntilDone.return_value = True

    @patch.object(speech.neural_pack, 'choices', return_value=[])
    def test_local_inventory_skips_malformed_tokens_without_speaking(self, _pack):
        self.assertEqual(speech.voices(), [dict(name="Voice A", language="en"), dict(name="Voice B", language="de")])
        self.speaker.Speak.assert_not_called()
        self.com.CoInitialize.assert_called_once()
        self.com.CoUninitialize.assert_called_once()

    def test_italian_system_voice_selection_uses_reply_language_or_explicit_voice(self):
        self.tokens[0].GetAttribute.return_value = "410"
        rows = speech.voices()
        self.assertEqual(rows[0], {"name": "Voice A", "language": "it"})
        self.assertEqual(speech._select(rows, Voice(hear="de"), "it"), 0)
        self.assertEqual(speech._select(rows, Voice(hear="it", language="de"), "it"), 1)
        self.assertEqual(speech._select(rows, Voice(name="Voice B", language="it"), "en"), 1)
        self.assertIsNone(speech._select(rows[1:], Voice(language="it"), "en"))
        self.assertIsNone(speech._select(rows, Voice(name="Missing", language="it"), "it"))
        self.speaker.Speak.assert_not_called()

    async def test_language_rate_and_volume_apply_to_this_voice_only(self):
        self.assertTrue(await speech.speak("Ja, ich höre.", Voice(rate=-2, volume=64)))
        self.assertIs(self.speaker.Voice, self.tokens[2])
        self.assertEqual((self.speaker.Rate, self.speaker.Volume), (-2, 64))
        self.speaker.Speak.assert_called_once_with("Ja, ich höre.", 17)
        self.wav.Open.assert_not_called()
        self.assertTrue(await speech.speak("Yes.", Voice(name="Voice A")))
        self.assertIs(self.speaker.Voice, self.tokens[0])

    async def test_missing_voice_and_markup_never_trigger_a_fallback(self):
        for text in ("", "Hello\nthere", "<speak>Example</speak>", "[[volm 1]]", "x" * 241):
            self.assertFalse(await speech.speak(text, Voice()))
        self.assertFalse(await speech.speak("Hello.", Voice(mode="off")))
        self.dispatch.assert_not_called()
        self.assertFalse(await speech.speak("Hello.", Voice(name="Voice")))
        self.assertFalse(await speech.speak("Hello.", Voice(language="fr")))
        self.speaker.Speak.assert_not_called()
        self.start.assert_not_called()

    def test_private_wav_check_selects_output_before_speaking(self):
        def verify(*_):
            self.wav.Open.assert_called_once_with("test.wav", 3, False)
            self.assertIs(self.speaker.AudioOutputStream, self.wav)
        self.speaker.Speak.side_effect = verify
        self.assertTrue(speech._sapi("Test.", Voice(), "de", threading.Event(), wav_path="test.wav"))
        self.wav.Close.assert_called_once()
        self.speaker.Speak.assert_called_once_with("Test.", 17)

    async def test_cancel_purges_and_rejects_an_overlapping_reply(self):
        started = threading.Event()

        def wait(ms):
            started.set()
            return ms == 200 or threading.Event().wait(.01)

        self.speaker.WaitUntilDone.side_effect = wait
        task = asyncio.create_task(speech.speak("First.", Voice()))
        self.assertTrue(await asyncio.to_thread(started.wait, 1))
        self.assertFalse(await speech.speak("Second.", Voice()))
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.speaker.Speak.call_args_list, [call("First.", 17), call("", 19)])
        self.com.CoUninitialize.assert_called_once()

    async def test_deadline_purges_a_stalled_voice(self):
        with patch.object(speech, "_TIMEOUT", 0):
            self.assertFalse(await speech.speak("Test.", Voice()))
        self.assertEqual(self.speaker.Speak.call_args_list, [call("Test.", 17), call("", 19)])

    async def test_say_uses_exact_multiword_voice_and_plain_stdin(self):
        speech.sys.platform = "darwin"
        self.run.return_value.stdout = b"Example Speaker       de_DE    # Hallo\nEnglish en_US\n"
        self.assertEqual(speech.voices(), [dict(name="Example Speaker", language="de"),
                                          dict(name="English", language="en")])
        process = self.start.return_value
        process.returncode = process.poll.return_value = 0
        self.assertTrue(await speech.speak("-o file", Voice(name="Example Speaker", rate=2)))
        self.assertEqual(self.start.call_args.args[0], ["/usr/bin/say", "-v", "Example Speaker", "-r", "205"])
        process.stdin.__enter__.return_value.write.assert_called_once_with(b"-o file\n")

    async def test_espeak_fallback_stops_only_its_own_process(self):
        speech.sys.platform = "linux"
        self.which.side_effect = [None, "/usr/bin/espeak"]
        self.run.return_value.stdout = b"Pty Language Age/Gender VoiceName File\n 5 de --/M German gmw/de\n"
        process = self.start.return_value
        started = threading.Event()
        process.poll.side_effect = lambda: started.set()
        task = asyncio.create_task(speech.speak("Test.", Voice(volume=62)))
        self.assertTrue(await asyncio.to_thread(started.wait, 1))
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.start.call_args.args[0],
                         ["/usr/bin/espeak", "-v", "German", "-s", "175", "-a", "62", "--stdin"])
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=.5)

    async def test_missing_linux_engine_is_silent(self):
        speech.sys.platform = "linux"
        self.which.return_value = None
        self.assertEqual(speech.voices(), [])
        self.assertFalse(await speech.speak("Test.", Voice()))
        self.start.assert_not_called()
