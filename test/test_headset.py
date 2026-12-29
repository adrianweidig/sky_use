"""Short local name checks. No system devices, model loads or user files."""
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import live_voice, wake_decision, wake_audio, wake_pattern


class VoiceName(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.voice = live_voice.Voice(word="Aurora", hear="de")
        self.decision = self.enterContext(patch.object(wake_decision, "confirm", new_callable=AsyncMock, return_value=True))
        self.second = self.enterContext(patch.object(wake_decision, "_second_recognizer", return_value=""))
        self.enabled = self.enterContext(patch.object(wake_audio, "hybrid_enabled", return_value=False))
        self.pcm = bytes(32000)

    async def verify(self, text):
        return await wake_decision.check_recording(text, self.pcm, self.voice, lambda _: None, primary="parakeet:v3")

    async def test_configured_names_and_greetings_across_languages(self):
        for phrase, language, spoken in (("Aurora","de","Hallo, Aurora!"), ("Orion","en","Hey Orion."),
                                        ("Soleil","fr","Bonjour Soleil"), ("Luz Azul","es","Hola, luz azul"),
                                        ("星光","zh","你好，星光。"), ("Sky Pilot","auto","SkyPilot.")):
            self.voice = live_voice.Voice(word=phrase, hear=language)
            self.assertEqual(await self.verify(spoken), (True, None), spoken)
        self.decision.assert_not_called()
        self.second.assert_not_called()

    async def test_secondary_model_receives_language_and_cannot_pass_a_task(self):
        self.voice = live_voice.Voice(word="Mercury", hear="en")
        self.second.return_value = "Mercury, open Notes."
        self.assertEqual(await self.verify("Martin"), (False, None))
        self.second.assert_called_once_with(self.pcm, "en")
        self.second.return_value = "Mercury."
        self.assertEqual(await self.verify("Martin"), (True, None))
        self.decision.assert_not_called()

    async def test_cleaned_audio_is_for_secondary_evidence_only(self):
        from skydive_pipeline import wake_signal
        adjusted = b"\x00\x01" * 16000
        with patch.object(wake_signal, "prepare", return_value=adjusted) as clean:
            self.assertEqual(await self.verify("Stopp."), (False, None))
            self.assertEqual(await self.verify("Aurora, öffne Rechner."), (True, "öffne Rechner."))
            clean.assert_not_called()
            self.second.return_value = "Aurora, öffne Rechner."
            self.assertEqual(await self.verify("Aurelia"), (False, None))
            self.second.assert_called_once_with(adjusted, "de")
            self.second.return_value = "Aurora."
            self.assertEqual(await self.verify("Aurelia"), (True, None))

    async def test_only_exact_prefix_allows_a_supported_inline_command(self):
        for word in ("Nova", "Computer", "Hey Robin", "Aurora"):
            self.voice = live_voice.Voice(word=word, hear="de")
            self.assertEqual(await self.verify(word + ", öffne Rechner."), (True, "öffne Rechner."))
            self.assertEqual(await self.verify("Bitte " + word + ", öffne Rechner."), (False, None))
        for text in ("Aurorra öffne Outlook.", "Hallo Aurora, öffne Outlook.", "Aurorastopp", "Auro ra öffne Rechner"):
            self.assertEqual(await self.verify(text), (False, None), text)
        self.decision.assert_not_called()

    async def test_freefall_cleanup_can_wake_but_never_turn_annotations_into_commands(self):
        self.assertEqual(await self.verify("[noise] Aurora."), (True, None))
        self.assertEqual(await self.verify("[noise] Aurora, öffne Rechner."), (False, None))
        self.assertEqual(await self.verify("[noise]"), (False, None))
        self.decision.assert_not_called()

    async def test_no_decision_for_unrelated_utterances(self):
        for word in ("Eintrag", "Birne", "guten Tag", "Apfel", "Stern Lichtung", "Orange.", "Hallo Anna", "Stopp"):
            self.assertEqual(await self.verify(word), (False, None))
        self.decision.assert_not_called()

    async def test_independent_detectors_can_only_request_a_fresh_turn(self):
        from skydive_pipeline import wake_models
        self.decision.return_value = False
        self.pcm = b"\x00\x08\x00\xf8" * 8000
        with (patch.object(wake_models, "available", return_value={"sherpa":{}}) as get,
              patch.object(wake_models, "keyword", return_value=True) as keyword,
              patch.object(wake_models, "open_wake_score", return_value=.996) as greet):
            self.assertEqual(await self.verify(""), (False, None))
            get.assert_not_called()
            self.enabled.return_value = True
            self.second.return_value = "Alba"
            self.assertEqual(await self.verify(""), (True, None))
            self.second.return_value = ""
            self.assertEqual(await self.verify("Alba"), (True, None))
            keyword.reset_mock()
            for text in ("Stopp", "Öffne Outlook", "Aurorra Outlook", "Hey Aurora öffne Outlook"):
                self.assertEqual(await self.verify(text), (False, None), text)
            self.second.return_value = "Stopp."
            self.assertEqual(await self.verify(""), (False, None))
            self.decision.return_value = True
            self.assertEqual(await self.verify("Aurorra"), (False, None))
            self.decision.assert_not_awaited()
            self.decision.return_value = False
            keyword.assert_not_called()
            self.second.return_value = ""
            keyword.side_effect = lambda *_, strict=False: not strict
            self.assertEqual(await self.verify(""), (False, None))
            self.assertEqual(await self.verify("Aurorra."), (True, None))
            get.return_value = {"sherpa":{}, "openwakeword":{}}
            greet.return_value = .66
            self.assertEqual(await self.verify(""), (True, None))
            keyword.side_effect = ValueError()
            self.assertEqual(await self.verify(""), (False, None))
            greet.return_value = .996
            self.assertEqual(await self.verify(""), (True, None))
            self.pcm = bytes(32000)
            self.assertEqual(await self.verify(""), (False, None))

    async def test_short_competing_name_does_not_get_overruled(self):
        self.voice = live_voice.Voice(word="Nova", hear="de")
        self.second.return_value = "Nova"
        self.assertEqual(await self.verify("Nora."), (False, None))
        self.assertEqual(await self.verify("Hey Nora!"), (False, None))
        self.second.assert_not_called()
        self.assertEqual(await self.verify("Hey Nova!"), (True, None))

    async def test_short_name_checks_a_sound_hit_when_opted_in(self):
        async def sample(rate):
            yield bytes(960)
        detector = Mock(short_name=True)
        segment = Mock()
        segment.feed.return_value = self.pcm
        verify = AsyncMock(return_value=False)
        with (patch.object(wake_audio, "Segments", return_value=segment),
              patch.object(wake_audio.microphone, "pcm16", sample),
              patch.object(wake_audio, "accepts", return_value=True)):
            self.assertFalse(await wake_audio.wait(detector, Mock(), once=True, mark=Mock(), verify=verify))
            verify.assert_awaited_once_with(self.pcm, acoustic=True)

    async def test_credentials_and_audio_not_needed_for_explicit_alternate(self):
        self.voice = live_voice.Voice(word="Marina", alternate="Marinna")
        self.assertEqual(await self.verify("Marinna!"), (True, None))
        self.assertEqual(await self.verify("Marinna, open Notes"), (False, None))
        self.second.assert_not_called()
        self.decision.assert_not_called()

    async def test_device_specific_thresholds(self):
        primary = Mock(threshold=.11)
        primary.score.return_value = .18
        primary.device = Mock(threshold=.21)
        primary.device.score.return_value = .2
        self.assertTrue(wake_audio.accepts(primary, []))
        primary.device.score.return_value = .22
        self.assertFalse(wake_audio.accepts(primary, []))
        primary.score.return_value = .10
        self.assertTrue(wake_audio.accepts(primary, []))


class VerificationProfiles(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(live_voice, "settings_path", return_value=self.home / "live-voice.json"))

    def test_existing_choice_and_new_phrases_are_independent(self):
        legacy = self.home / "local-wake.txt"
        legacy.write_text("Orion", encoding="utf-8")
        self.assertTrue(wake_audio.hybrid_enabled("ORION"))
        self.assertFalse(wake_audio.hybrid_enabled("Luna"))
        wake_audio.set_hybrid("Luna", True)
        wake_audio.set_hybrid("Orion", False)
        self.assertFalse(wake_audio.hybrid_enabled("Orion"))
        self.assertTrue(wake_audio.hybrid_enabled("LUNA"))
        self.assertFalse(wake_audio.hybrid_enabled("Meine Luna"))
        self.assertEqual(legacy.read_text(encoding="utf-8"), "Orion")
        with self.assertRaises(ValueError):
            wake_audio.set_hybrid("Stopp", True)
        self.assertFalse(wake_audio.hybrid_enabled("Stopp"))

    def test_opt_in_without_enrollment_uses_only_complete_token_sequences(self):
        from types import SimpleNamespace
        from skydive_pipeline import wake_keywords, wake_models, studio_listen_fields
        voice = live_voice.Voice(word="Silver Moon", hear="en")
        profile = SimpleNamespace(enrolled=False, saved=voice, skip_pattern=False)
        wake_audio.set_hybrid(voice.word, True)
        self.assertTrue(studio_listen_fields.Profile.uses_pattern(profile, voice))
        self.assertIsNone(wake_audio.load(voice.word, optional=True))
        root = wake_models.base() / "sherpa"
        root.mkdir(parents=True)
        (root / "tokens.txt").write_text("▁SILV 1\n▁SIL 2\nVER 3\n▁MOON 4\n", encoding="utf-8")
        self.assertEqual(wake_models.available(voice)["sherpa"], ("▁SIL", "VER", "▁MOON"))
        self.assertFalse(wake_models.available(live_voice.Voice(word="Silver Cloud")))
        self.assertFalse(wake_keywords.encode("word #0.1", {}))
        profile.skip_pattern = True
        self.assertFalse(studio_listen_fields.Profile.uses_pattern(profile, voice))

    def test_missing_ambiguous_and_foreign_model_files_are_ignored(self):
        from skydive_pipeline import wake_models as w
        import json
        root = w.base()
        root.mkdir()
        one = live_voice.Voice(word="Aurora",hear="en")
        file = root/"wake-models.json"
        row = dict(word="Aurora",hear="en",sherpa=dict(file="../other",sha256="0"))
        self.assertFalse(w.binding(one))
        file.write_text(json.dumps([row]),encoding="utf-8")
        self.assertEqual(w.binding(one), row)
        for other in (live_voice.Voice(word="Orion", hear="en"),live_voice.Voice(word="Aurora",hear="fr")):
            self.assertFalse(w.binding(other))
        with self.assertRaises(ValueError):
            w.asset(row,"sherpa",root)
        file.write_text(json.dumps([row,row]),encoding="utf-8")
        self.assertFalse(w.binding(one))
        file.write_text("invalid",encoding="utf-8")
        self.assertFalse(w.binding(one))


class Training(unittest.TestCase):
    def test_sixth_example_recovers_from_one_inconsistent_first_sample(self):
        from test_wake_pattern import A, B, np, signal
        if np is None:
            self.skipTest("local audio extra")
        examples = [wake_pattern.features(signal(A, .7, 1 + .014*i)) for i in range(-2, 3)]
        other = wake_pattern.features(signal(B))
        bank, model, ids = wake_pattern.shortlist([other] + examples)
        self.assertEqual(bank, examples)
        self.assertNotIn(0, ids)
        self.assertFalse(model.matches(signal(B)))
        with self.assertRaises(ValueError):
            wake_pattern.shortlist([examples[0]]*6)

    def test_select_quick_profile_with_disjoint_validation(self):
        from test_wake_pattern import A, B, np, signal
        if np is None:
            self.skipTest("local audio extra")
        samples = [wake_pattern.features(signal(A, .7, 1 + .014*i)) for i in range(-4, 5)]
        other = wake_pattern.features(signal(B))
        recorded = [other] + samples
        legacy = wake_pattern.Detector
        def fail_long(bank):
            if len(bank) == 10:
                raise ValueError
            return legacy(bank)
        with patch.object(wake_pattern, "Detector", side_effect=fail_long):
            short = wake_pattern.training_bank(recorded)
            self.assertEqual(len(short), 5)
            self.assertTrue(all(x in recorded[:7] and x != other for x in short))
            with self.assertRaises(ValueError):
                wake_pattern.training_bank(recorded[:7] + [other]*3)
            with self.assertRaises(ValueError):
                wake_pattern.training_bank([samples[0]]*10)


class HeadsetCapture(unittest.IsolatedAsyncioTestCase):
    def test_short_click_before_phrase_does_not_consume_the_turn(self):
        loud = b"\x00\x08\x00\xf8" * 240
        quiet = bytes(960)
        stream = [loud]*3 + [quiet]*20 + [loud]*7 + [quiet]*13 + [loud]*7 + [quiet]*19
        parts = wake_audio.Segments(verify=True)
        results = [x for chunk in stream if (x := parts.feed(chunk,fast=False)) is not None]
        self.assertEqual(len(results), 1)
        self.assertIn(loud*7 + quiet*13 + loud*7, results[0])


    async def test_learning_keeps_one_stream_then_reopens_for_three_validation_trials(self):
        import threading
        from test_wake_pattern import A, np, signal
        from skydive_pipeline import studio_headset as h
        if np is None:
            self.skipTest("local audio extra")
        stop = threading.Event()
        selected = (17, "fixture", "headset")
        seq = []
        events = []
        def message(event):
            events.append(event)

        async def feed(*args):
            seq.append("open")
            try:
                current = seq.count("open")
                for i in (range(5) if current == 1 else [current+3]):
                    for _ in range(50):
                        yield bytes(960)
                    pcm = signal(A, .7, .975 + i * .009)
                    for k in range(0,len(pcm),960):
                        yield pcm[k:k+960].ljust(960, b"\0")
                    for _ in range(14):
                        yield bytes(960)
            finally:
                seq.append("close")

        from contextlib import nullcontext
        voice = live_voice.Voice(word="Sternlicht", hear="de", mode="off")
        with (patch.object(h, "microphone_lease", nullcontext),
              patch.object(h, "selected_input", return_value=selected),
              patch.object(h.wake_store, "has", return_value=True),
              patch.object(h.wake_audio, "load", return_value=None),
              patch.object(h.wake_store, "save") as store,
              patch.object(h.microphone, "_device_pcm", feed),
              patch.object(h.asyncio, "sleep", new_callable=AsyncMock)):
            result = await h.calibrate(selected, voice, message, stop, learn=True)
        self.assertIn("3 von 3", result[1])
        self.assertEqual(seq, ["open", "close"]*4)
        self.assertEqual(len([s for s in events if s[1].startswith("Jetzt")]), 8)
        store.assert_called_once()

    async def test_esc_during_countdown_aborts_without_prompt(self):
        import threading
        from skydive_pipeline import studio_headset as h
        stop = threading.Event()
        async def cancelled():
            stop.set()
            yield bytes(960)
        with self.assertRaises(h.Cancelled):
            await h._listen(cancelled(), self.fail, stop)


class Reference(unittest.TestCase):
    def test_require_absolute_score_and_separation(self):
        from skydive_pipeline import wake_reference as w
        for row, hit in [((.85, .55), False), ((.94, .93), False), ((.91, .86), True)]:
            with patch.object(w,"scores",return_value=row):
                self.assertEqual(w.matches(None,b"",{}), hit)

    def test_constant_noise_and_missing_bank_are_never_valid(self):
        from skydive_pipeline import wake_reference as w
        from test_wake_pattern import np
        import tempfile
        if np is None:
            self.skipTest("local audio extra")
        self.assertIsNone(w.encode(None, bytes(16000)))
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/"test.bin"
            with self.assertRaises(OSError):
                w._load(file, 54)
            file.write_bytes(b"short")
            with self.assertRaises(ValueError):
                w._load(file, 54)


class Reply(unittest.TestCase):
    def test_ack_and_sentences_play_in_one_stream(self):
        from skydive_pipeline import neural_speech as ns
        import threading
        voice = live_voice.Voice(name="Supertonic 3 M5",hear="de",answer="Ja, bereit.")
        with patch.object(ns.pack,"installed",return_value=True), patch.object(
                ns,"_render_part",side_effect=[b"12",b"34",b"56",b"78"]) as render:
            for text, first, last in [("Ja, bereit.",b"12",b"34"), ("Erster Satz. Zweiter Satz.",b"56",b"78")]:
                result=ns.render(text,voice,"de",threading.Event())
                self.assertEqual(result.pcm,first+bytes(2*(result.rate*95//1000))+last)
            self.assertEqual([(c.args[0],c.args[2]) for c in render.call_args_list],
                             [("Ja.","de"),("bereit.","de"),("Erster Satz.","de"),("Zweiter Satz.","de")])
