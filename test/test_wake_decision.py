"""No live services, devices or saved speech."""
import unittest
from unittest.mock import patch, AsyncMock
from types import SimpleNamespace
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import wake_decision as d, live_speech as ls, live_voice as v


class WakeDecision(unittest.IsolatedAsyncioTestCase):
    def test_strict_threshold(self):
        for row in ([1,[.2,.8]], [0,[.1,.9]], [1,[0,1.1]], [1,[0,float("nan")]]):
            self.assertFalse(d.accepted(row))
        self.assertTrue(d.accepted([1,[.19,.81]]))

    async def test_only_close_spelling_may_reach_local_decision(self):
        with patch.object(d, "confirm", new_callable=AsyncMock, return_value=True) as confirm:
            for word, language, phrase in (("Lunaris","en","Lunarris"),
                                            ("Céleste","fr","Celeste"),
                                            ("Hallo Aurora","de","Hallo Aurorra")):
                voice = v.Voice(word=word, hear=language)
                self.assertEqual(await d.check_phrase(phrase, voice, None), (True, None))
                confirm.assert_awaited_with(phrase.casefold(), voice, None)
            confirm.return_value = False
            self.assertEqual(await d.check_phrase("Hallo Aurorra.",voice,None),(False,None))

    async def test_similar_names_never_submit_inline_commands(self):
        voice = v.Voice(word="Aurora", hear="de")
        with patch.object(d, "confirm", new_callable=AsyncMock, return_value=True) as confirm:
            for phrase in ("Aurorra, öffne Outlook", "Aurorra wechsel das Fenster", "Aurorra, was siehst du?",
                           "Bitte Aurora", "Aurelia", "Aura", "Hey Aurorra starte die Musik", "Aurora stopp"):
                self.assertEqual(await d.check_phrase(phrase, voice, None), (False, None), phrase)
            confirm.assert_not_called()

    async def test_remote_or_missing_service_fails_closed(self):
        from skydive_pipeline import config, text_choice, connection
        voice = v.Voice(word="Aurora", hear="en")
        endpoint = SimpleNamespace(remote=True, model="other")
        with (patch.object(config.Settings, "load", return_value=None),
              patch.object(connection, "require_input", return_value=endpoint),
              patch.object(text_choice, "choose") as choose):
            self.assertFalse(await d.confirm("aurorra", voice, lambda _: None))
            choose.assert_not_called()

    async def test_no_fuzzy_wake_for_conversation_or_unrestricted_input(self):
        voice = v.Voice(word="Sternlicht", hear="de")
        with patch.object(d, "confirm", new_callable=AsyncMock, return_value=True) as confirm:
            for raw in ("Ja was", "Ja wissen", "Öffne Outlook", "Ja, was siehst du?", "Stern Lichtung öffne Outlook",
                        "Sternliht, tippe Hallo", "Sternliht, öffne Unbekannt", "Sternliht, verfasse eine E-Mail",
                        "Sternliht, öffne Outlook und lösche etwas", "Sternliht, was war das Passwort?"):
                self.assertEqual(await d.check_phrase(raw, voice, None), (False, None), raw)
            confirm.assert_not_awaited()

    async def test_stop_wins_before_hybrid_decision(self):
        from skyuse_pilot import Halt
        live = SimpleNamespace(opts=SimpleNamespace(stt="parakeet:v3",mic=True,lang="de"),
                               check=lambda:None, announce=lambda:None)
        s = ls.Speech(live)
        s.voice = v.Voice(word="Sternlicht", hear="de")
        s.worker = AsyncMock()
        s.worker.transcribe.side_effect = ["Stopp.", "Sternlicht, stopp!"]
        with patch.object(d, "confirm", new_callable=AsyncMock) as confirm:
            for _ in range(2):
                with self.assertRaisesRegex(Halt, "voice_stop"):
                    await s._verify(b"pcm")
                self.assertIsNone(s.inline)
            confirm.assert_not_awaited()

    async def test_long_reply(self):
        live = SimpleNamespace(opts=SimpleNamespace(mic=True,lang="de",speak="replies"),
                               check=lambda:None, announce=lambda:None)
        text = "Heute ist der erste Test. " * 9 + "Ende."
        with patch("skydive_pipeline.local_speech_output.speak",new_callable=AsyncMock,return_value=True) as say:
            self.assertTrue(await ls.Speech(live).say(text))
            self.assertEqual(" ".join(a.args[0] for a in say.await_args_list),text)
