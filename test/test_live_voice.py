"""Silent Live turns and in-memory preferences. No model, device, file or network access."""
import argparse
import asyncio
from dataclasses import asdict, replace
import io
import json
import os
from pathlib import Path
import stat
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_dictate as dictate
from skyuse_pilot import Halt
from skydive_pipeline import live_speech, live_voice as voice, local_speech_output as output, neural_catalog

JARVIS = voice.Voice(word="Jarvis", answer="Ja, Sir.", hear="de", language="de", wait=8)
EXPIRE = object()
INPUT_LANGS = ("de", "en", "es", "fr", "pt", "zh", "it", "nl", "pl")
SUPERTONIC_LANGS = set(
    "en ko ja ar bg cs da de el es et fi fr hi hr hu id it lt lv nl pl pt ro ru sk sl sv tr uk vi".split()
)


def options(preference=JARVIS, *, mic=True):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    voice.add_arguments(parser)
    opts = parser.parse_args(preference.args())
    opts.mic, opts.lang, opts.stt = mic, "de", "whisper:small"
    return opts


class VoiceTurns(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events, self.log = [], []
        self.owner = SimpleNamespace(opts=options(), requests=1, check=Mock(), voice_draft=None,
                                     announce=lambda: self.events.append(self.speech.event()))
        self.speech = live_speech.Speech(self.owner)
        self.transcribe = self.enterContext(patch.object(dictate, "transcribe", side_effect=self.read))
        self.spoken = self.enterContext(patch.object(output, "speak", side_effect=self.say))
        self.enterContext(patch.object(asyncio, "sleep", side_effect=lambda delay: self.log.append("pause")))

    async def read(self, stt, **kw):
        report, session = dictate._mic_status.get()
        self.assertIs(session, self.speech.session)
        self.assertTrue(session._active)
        self.assertEqual(stt, self.owner.opts.stt)
        self.log.append("listen")
        report("listening")
        value = next(self.utterances)
        timer = self.speech.deadline
        if timer is not None:
            remaining = timer.when() - asyncio.get_running_loop().time()
            self.assertAlmostEqual(remaining, self.speech.voice.wait, delta=.5)
        if value is EXPIRE:
            self.assertIsNotNone(timer)
            timer.reschedule(0)
            await asyncio.Event().wait()
        if isinstance(value, Exception):
            raise value
        report("speech")
        if timer is not None:
            self.assertIsNone(timer.when(), "Recognition continues after speech starts")
        report("transcribing")
        return value

    async def say(self, text, preference, language):
        self.log.append((text, self.speech.session._active))
        return True

    async def hear(self, *utterances):
        self.utterances = iter(utterances)
        return await self.speech.hear()

    async def test_wake_then_answer_then_one_command_without_feedback_or_partial_planning(self):
        self.owner.opts.prepare_direct = True
        self.assertEqual(await self.hear("Jarvis!", "Öffne Outlook"), "Öffne Outlook")
        self.assertEqual(self.log, ["listen", ("Ja, Sir.", False), "pause", "listen"])
        self.assertFalse(self.speech.session._active)
        self.assertIsNone(self.speech.deadline)
        self.assertTrue(any(e["mic_stage"] == "awake" and e["awaiting_command"] for e in self.events))
        self.assertTrue(all(not call.kwargs for call in self.transcribe.await_args_list))
        self.assertIsNone(await self.hear("Öffne Outlook"))
        self.assertEqual(self.speech.notice, "wake_missing")
        self.spoken.assert_awaited_once_with("Ja, Sir.", JARVIS, "de")
        for private in ("Öffne Outlook", "Jarvis", "Ja, Sir."):
            self.assertNotIn(private, str(self.events))

    async def test_studio_can_show_a_miss_without_arming_or_logging_it(self):
        self.enterContext(patch("skydive_pipeline.wake_audio.hybrid_enabled",return_value=False))
        private = []
        self.owner.emit = private.append
        self.owner.opts.studio_heard = True
        self.assertIsNone(await self.hear("Not the name"))
        self.assertEqual(private, [{"event": "heard", "text": "Not the name"}])
        self.assertNotIn("Not the name", repr(self.events))
        self.assertFalse(self.speech.armed)
        self.assertEqual(self.speech.notice, "wake_missing")
        self.assertIsNone(await self.hear("invalid\nline"))
        self.assertEqual(len(private), 1)
        self.spoken.assert_not_awaited()

    async def test_neural_cue_is_prepared_once_before_standard_listening(self):
        self.speech.voice = replace(JARVIS, name="Supertonic 3 M5")
        cue = object()

        async def prepare(text, voice, lang):
            self.assertFalse(self.speech.session._active)
            self.log.append("prepare")
            return cue

        async def play(handle):
            self.assertIs(handle, cue)
            self.assertFalse(self.speech.session._active)
            self.log.append("cached")
            return True

        with patch.object(output, "prepare_reply", side_effect=prepare) as ready, \
                patch.object(output, "play_reply", side_effect=play) as played:
            self.assertIsNone(await self.hear("Janis"))
            self.assertEqual(self.log, ["prepare", "listen"])
            self.assertEqual(await self.hear("Jarvis", "Kalender"), "Kalender")
            self.speech.clear(end=False)
            self.assertEqual(await self.hear("Jarvis", "Uhr"), "Uhr")
            self.assertEqual(await self.hear("Jarvis, zeig den Text"), "zeig den Text")
            ready.assert_awaited_once_with("Ja, Sir.", self.speech.voice, "de")
            self.assertEqual(played.await_count, 2)
            self.spoken.assert_not_awaited()
            self.assertTrue(any(e.get("mic_stage") == "warming" for e in self.events))
            self.speech.clear()
            self.assertIsNone(self.speech.reply)

    async def test_failed_neural_cue_cannot_leave_a_second_utterance_armed(self):
        self.speech.voice = replace(JARVIS, name="Supertonic 3 M5")
        with patch.object(output, "prepare_reply", return_value=None) as ready, \
                patch.object(output, "play_reply", return_value=False) as played:
            with self.assertRaisesRegex(Halt, "^speech_unavailable$"):
                await self.hear("Jarvis")
            self.transcribe.assert_not_awaited()
            ready.return_value = object()
            with self.assertRaisesRegex(Halt, "^speech_unavailable$"):
                await self.hear("Jarvis", "Uhr")
            self.assertFalse(self.speech.armed)
            self.assertEqual(self.transcribe.await_count, 1)
            self.assertEqual(played.await_count, 1)
            self.spoken.assert_not_awaited()

    async def test_silent_preset_skips_all_synthesis(self):
        self.speech.voice = replace(JARVIS, name="Supertonic 3 M5", mode="off")
        with patch.object(output, "prepare_reply") as ready:
            self.assertEqual(await self.hear("Jarvis", "Kalender"), "Kalender")
            ready.assert_not_awaited()
            self.spoken.assert_not_awaited()

    async def test_inline_command_needs_no_acknowledgement_or_second_utterance(self):
        self.assertEqual(await self.hear("JARVIS, öffne Outlook."), "öffne Outlook.")
        self.transcribe.assert_awaited_once()
        self.spoken.assert_not_awaited()
        self.assertIsNone(await self.hear("Bitte Jarvis, öffne Outlook"))
        self.assertIsNone(await self.hear("Jarvison, öffne Outlook"))

    async def test_italian_replies_keep_requested_and_verified_actions_distinct(self):
        preference = voice.Voice(word="Aurora", hear="de")
        self.owner.opts = options(preference)
        self.owner.opts.lang = "it"
        self.speech = live_speech.Speech(self.owner)
        self.assertEqual(await self.hear("Aurora", "Mostra la finestra"), "Mostra la finestra")
        self.spoken.assert_awaited_once_with("Ti ascolto.", preference, "it")
        self.speech.queue("applied", "app_requested")
        self.assertEqual(self.speech.queued, "Ho richiesto l’apertura. Controlla la finestra.")
        self.speech.queue("applied", "window_focused")
        self.assertEqual(self.speech.queued, "Aperto.")
        self.speech.voice = replace(preference, language="fr")
        self.speech.queue("applied", "draft_verified")
        self.assertEqual(self.speech.queued, "Brouillon ouvert.")

    async def test_korean_reply_keeps_one_wake_gated_german_command(self):
        preference = voice.Voice(language="ko", hear="de")
        self.owner.opts = options(preference)
        self.speech = live_speech.Speech(self.owner)
        self.assertIsNone(await self.hear("Öffne Outlook"))
        self.assertEqual(await self.hear("SkyUse", "Öffne Outlook"), "Öffne Outlook")
        self.assertIsNone(await self.hear("Öffne Outlook"))
        self.spoken.assert_awaited_once_with(voice.SAY_YES["ko"], preference, "de")
        self.assertRegex(voice.SAY_YES["ko"], "[가-힣]")
        self.speech.queue("applied", "window_focused")
        self.assertEqual(self.speech.queued, live_speech._MESSAGES["opened"]["ko"])
        self.assertRegex(self.speech.queued, "[가-힣]")

    async def test_timeout_and_empty_followup_consume_the_single_attempt(self):
        for expired in (EXPIRE, dictate.DictationError("dictation_timeout"), dictate.DictationError("dictation_empty")):
            self.assertIsNone(await asyncio.wait_for(self.hear("Jarvis", expired), timeout=1))
            self.assertEqual(self.speech.notice, "command_expired")
            self.assertIsNone(self.speech.deadline)
            self.assertFalse(self.speech.session._active)
            self.assertIsNone(await self.hear("Öffne Outlook"))
            self.assertEqual(self.speech.notice, "wake_missing")

    async def test_manual_stop_during_reply_never_reopens_microphone(self):
        def check():
            if self.spoken.await_count:
                raise Halt("manual_stop")
        self.owner.check.side_effect = check
        with self.assertRaisesRegex(Halt, "^manual_stop$"):
            await self.hear("Jarvis", "Öffne Outlook")
        self.transcribe.assert_awaited_once()
        self.assertFalse(self.speech.session._active)
        self.assertFalse(self.speech.armed)

    async def test_cancel_pending_output_does_not_consume_a_followup(self):
        started = asyncio.Event()

        async def hold(*args):
            started.set()
            await asyncio.Event().wait()

        self.spoken.side_effect = hold
        task = asyncio.create_task(self.hear("Jarvis", "Öffne Outlook"))
        try:
            await asyncio.wait_for(started.wait(), timeout=1)
        finally:
            task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.transcribe.assert_awaited_once()
        self.assertFalse(self.speech.session._active)

    async def test_delayed_echo_cannot_become_a_command_even_if_reply_contains_wake_word(self):
        for answer, echo in (("Ja, Sir.", "JA, SIR!"), ("Ja, Sir.", "Ja Sir"), ("Ja, Sir.", "Ya, Sir"),
                             ("Jarvis, öffne Outlook.", "Jarvis, öffne Outlook.")):
            with self.subTest(echo=echo):
                self.speech.voice = replace(JARVIS, answer=answer)
                self.assertIsNone(await self.hear("Jarvis", echo))
                self.assertEqual(self.speech.notice, "echo_ignored")

    async def test_stop_with_or_without_wake_word_and_recognizer_cancellation(self):
        for words in (("Stopp!",), ("Jarvis abbrechen",), ("Jarvis", "Stopp"),
                      ("Jarvis, warte, stopp.",),("Jarvis. Warte. Stop .",),
                      ("Jarvis","Nein , stop ."),("Jarvis, stoppen .",),
                      (dictate.DictationError("dictation_cancelled"),)):
            with self.assertRaisesRegex(Halt, "^voice_stop$"):
                await self.hear(*words)
            self.assertFalse(self.speech.session._active)
            self.assertIsNone(self.speech.deadline)

    async def test_off_mode_is_silent_and_ack_mode_does_not_speak_results(self):
        self.speech.voice = replace(JARVIS, mode="off", answer="Öffne Outlook")
        self.speech.queue("opened", "private detail")
        self.assertEqual(await self.hear("Jarvis", "Öffne Outlook"), "Öffne Outlook")
        self.spoken.assert_not_awaited()
        self.speech.voice = replace(JARVIS, mode="ack")
        self.speech.queue("applied", "private detail")
        self.assertEqual(await self.hear("Jarvis", "Öffne Outlook"), "Öffne Outlook")
        self.spoken.assert_awaited_once()

    async def test_voice_failure_does_not_repeat_or_log_private_details(self):
        self.spoken.side_effect = [False, OSError("private voice detail")]
        for _ in range(2):
            self.assertEqual(await self.hear("Jarvis", "Öffne Outlook"), "Öffne Outlook")
            self.assertEqual(self.speech.notice, "speech_unavailable")
        self.assertEqual(self.spoken.await_count, 2)
        self.assertNotIn("private voice detail", str(self.events))
        with self.assertRaisesRegex(Halt, "^dictation_failed$"):
            await self.hear(dictate.DictationError("private recognition detail"))

    async def test_reply_queue_uses_fixed_messages_and_deduplicates_found_per_request(self):
        self.owner.requests = 0
        self.speech.queue("found", "private content")
        self.assertIsNone(self.speech.queued)
        self.owner.requests = 1
        self.speech.queue("found", "private content")
        self.assertEqual(await self.hear("Jarvis, weiter"), "weiter")
        self.spoken.assert_awaited_once_with("Hier ist das Ziel.", JARVIS, "de")
        self.speech.queue("found", "private content")
        self.assertIsNone(self.speech.queued)
        self.owner.requests = 2
        self.speech.queue("found", "private content")
        self.assertEqual(self.speech.queued, "Hier ist das Ziel.")
        self.speech.queue("needs_input", "full_access_required")
        self.assertEqual(self.speech.queued, "Für App-Wechsel zuerst Live stoppen und Vollzugriff wählen.")
        self.speech.queue("applied", "draft_verified")
        self.assertEqual(self.speech.queued, "Outlook-Entwurf geöffnet und geprüft. Nichts gesendet.")
        self.speech.clear()
        self.speech.queue("ready", None)
        self.assertIsNone(self.speech.queued)
        self.owner.opts.mic = False
        self.speech.queue("opened", "private content")
        self.assertEqual(self.speech.event(), {})
        self.assertIsNone(self.speech.queued)
        self.assertNotIn("private content", str((self.events, self.log)))


class VoiceOptions(unittest.TestCase):
    def test_isolated_stops_and_non_stops(self):
        for value in ("Computer warte Stop .","Computer. Nein! Stopp?",
                      "Computer. Stop, stop!", "Computer, bitte stoppen",
                      "Computer warte , stopp .","Computer STOP ,","Computer, no, stop.",
                      "Computer stoppt.","Computer, nein , stoppt"):
            self.assertEqual(voice.decode_heard(value,"Computer"),("stop",""),value)
        for value in ("stop the timer","nicht stoppen","bitte nicht abbrechen",
                      "Schreibe folgenden Text. Warte, stopp.","Stoppuhr starten",
                      "Nein, stock","Nein","Stoff","neun Stopp"):
            self.assertEqual(voice.decode_heard("Computer, "+value,"Computer"),("task",value))
        self.assertEqual(voice.decode_heard("Computr, warte, Stopp .","Computer",
                                          alternate="Computr"),("stop",""))

    def test_merged_repetitions_cannot_be_submitted_as_actions(self):
        for word in ("Orbit", "Hallo Computer", "SkyUse"):
            self.assertEqual(voice.decode_heard(f"{word}, {word}! {word}.", word), ("wake", ""))
            self.assertEqual(voice.decode_heard(f"{word}, {word}, type test.", word), ("ignore", ""))
            self.assertEqual(voice.decode_heard(f"{word}, {word}, Stopp.", word), ("stop", ""))
        self.assertEqual(voice.decode_heard("Jarvis, Javis, click.", "Jarvis", alternate="Javis"),
                         ("ignore", ""))

    def test_one_chosen_variant_wakes_on_its_own_and_never_arms_inline_requests(self):
        alt = replace(JARVIS, alternate="Javis")
        self.assertEqual(voice.Voice.from_options(options(alt)), alt)
        self.assertEqual(voice.decode_heard("Javis.", "Jarvis"), ("ignore", ""))
        for armed in (True, False):
            def classify(text):
                return voice.decode_heard(text, "Jarvis", alternate="Javis", armed=armed)
            self.assertEqual(classify("JAVIS!"), ("wake", ""))
            self.assertEqual(classify("Javis, open Notes"), ("ignore", ""))
            self.assertEqual(classify("Javis Stop"), ("stop", ""))
            self.assertEqual(classify("Jarvis, open Notes"), ("task", "open Notes"))
        self.assertEqual(voice.alternate_candidate("Jarvis", "Javis."), "Javis")
        for variant in ("Chavez", "Jarvis", "jarvis", "Javi", "Javis mail", "Javi5",
                        "Javis@example.org", "[Javis]", "Javis, hi", "Javis-stop", 42, None):
            with self.subTest(variant=variant):
                self.assertEqual(voice.alternate_candidate("Jarvis", variant), "")
                with self.assertRaises(ValueError):
                    replace(JARVIS, alternate=variant)
        self.assertFalse(voice.valid_alternate("Fermo", "Ferma"))

    def test_italian_stop_is_a_whole_utterance_and_reserved_wake_word(self):
        for word in ("Ferma", "Fermati", "Annulla", "Interrompi"):
            self.assertFalse(voice.valid_word(word))
            self.assertEqual(voice.decode_heard(word + "!", "Aurora"), ("stop", ""))
            self.assertEqual(voice.decode_heard("Aurora, " + word, "Aurora"), ("stop", ""))
        sentence = "Interrompi la riproduzione"
        self.assertEqual(voice.decode_heard(sentence, "Aurora"), ("ignore", ""))
        self.assertEqual(voice.decode_heard(sentence, "Aurora", armed=True), ("task", sentence))

    def test_italian_reply_and_recognition_hint_are_independent(self):
        for ui, hear, output, answer in (("it", "auto", "auto", "Ti ascolto."),
                                        ("de", "de", "it", "Ti ascolto."),
                                        ("it", "it", "en", "I'm listening.")):
            with self.subTest(ui=ui, hear=hear, output=output), patch.dict(os.environ, {}, clear=True):
                settings = voice.Voice(hear=hear, language=output)
                opts = options(settings)
                opts.lang = ui
                voice.configure(opts)
                self.assertEqual(os.environ.get("FREEFALL_STT_LANGUAGE"), None if hear == "auto" else hear)
                self.assertEqual(settings.acknowledgment(ui), answer)

    def test_complete_reply_catalog_preserves_system_chinese_and_original_input_hints(self):
        self.assertEqual(tuple(voice.LANGS), INPUT_LANGS)
        expected = SUPERTONIC_LANGS | {"zh"}
        self.assertCountEqual(voice.REPLY_LANGS, expected)
        self.assertEqual({lang for lang in expected if neural_catalog.supported(lang)}, SUPERTONIC_LANGS)
        self.assertFalse(neural_catalog.supported("xx"))
        self.assertEqual(set(voice.SAY_YES), expected)
        for key, phrases in live_speech._MESSAGES.items():
            self.assertEqual(set(phrases), expected, key)

    def test_output_only_languages_are_invalid_recognizer_hints(self):
        parser = argparse.ArgumentParser(allow_abbrev=False, exit_on_error=False)
        voice.add_arguments(parser)
        for lang in sorted(SUPERTONIC_LANGS.difference(INPUT_LANGS)):
            with self.subTest(lang=lang):
                with self.assertRaises(ValueError):
                    voice.Voice(hear=lang)
                with self.assertRaises(argparse.ArgumentError):
                    parser.parse_args(["--speech-language", lang])

    def test_wake_word_boundaries_unicode_and_stop_variants(self):
        for word, phrase, task in (("SkyUse", "Sky Use, show Next", "show Next"),
                                   ("Hey Zoé", "HEY  Zoe\u0301: montre la suite", "montre la suite"),
                                   ("Buenos días", "Buenos días, abre correo", "abre correo"),
                                   ("助手", "助手，打开邮件", "打开邮件")):
            self.assertTrue(voice.valid_word(word))
            self.assertEqual(voice.decode_heard(phrase, word), ("task", task))
        for stop in ("Stopp!", "Cancel", "Arrête.", "Cancelar", "Dừng lại", "停止！", "取消",
                     "Fermati", "Annuleren", "Zatrzymaj!"):
            with self.subTest(stop=stop):
                self.assertEqual(voice.decode_heard(stop, "Jarvis"), ("stop", ""))
                self.assertEqual(voice.decode_heard("Jarvis, " + stop, "Jarvis"), ("stop", ""))
        for invalid in ("", "word\ncommand", "x" * 1025, None):
            self.assertEqual(voice.decode_heard(invalid, "Jarvis", armed=True), ("ignore", ""))

    def test_language_selection_cli_round_trip_and_session_only_microphone(self):
        for lang in voice.REPLY_LANGS:
            with self.subTest(lang=lang), patch.dict(os.environ, {}, clear=True):
                hint = lang if lang in INPUT_LANGS else "de"
                preference = voice.Voice(language=lang, hear=hint, name="Voice A", rate=-3, volume=52, wait=30)
                opts = options(preference)
                self.assertEqual(voice.Voice.from_options(opts), preference)
                voice.configure(opts)
                self.assertEqual(os.environ["FREEFALL_STT_LANGUAGE"], hint)
                self.assertEqual(opts.lang, "de")
                self.assertEqual(preference.acknowledgment("de"), voice.SAY_YES[lang])
                self.assertTrue(voice.safe_line(voice.SAY_YES[lang], 100))
                for key, phrases in live_speech._MESSAGES.items():
                    self.assertEqual(live_speech.response(key, lang), phrases[lang])
                    self.assertTrue(voice.safe_line(phrases[lang], 240), key)
        self.assertEqual(len({live_speech.response("opened", lang) for lang in voice.LANGS}), 9)
        self.assertEqual(voice.Voice().acknowledgment("unknown"), voice.SAY_YES["en"])
        self.assertEqual(JARVIS.acknowledgment("es"), "Ja, Sir.")
        opts = options()
        with patch.dict(os.environ, {"FREEFALL_STT_CUSTOM_WORDS": "Example,Jarvis"}, clear=True):
            opts.mic_device = 3
            opts.mic_device_key = "a" * 64
            voice.configure(opts)
            self.assertEqual(os.environ["SKYUSE_MIC_DEVICE"], "3")
            self.assertEqual(os.environ["SKYUSE_MIC_DEVICE_KEY"], opts.mic_device_key)
            self.assertEqual(os.environ["FREEFALL_STT_LANGUAGE"], "de")
            self.assertEqual(os.environ["FREEFALL_STT_CUSTOM_WORDS"], "Example,Jarvis")
            opts.mic = False
            with self.assertRaisesRegex(ValueError, "invalid_microphone"):
                voice.configure(opts)
            opts.mic_device = None
            opts.mic_device_key = None
            voice.configure(opts)
            self.assertNotIn("SKYUSE_MIC_DEVICE", os.environ)
            self.assertNotIn("SKYUSE_MIC_DEVICE_KEY", os.environ)

    def test_wake_phrase_does_not_replace_profile_spelling_hints(self):
        with patch.dict(os.environ, {}, clear=True):
            voice.configure(options())
            self.assertNotIn("FREEFALL_STT_CUSTOM_WORDS", os.environ)
            self.assertEqual(voice.decode_heard("jarvis", "Jarvis"), ("wake", ""))

    def test_personal_studio_worker_respects_custom_recognizer_directory(self):
        for directory in ("", "custom-models"):
            opts = options()
            opts.stdio = opts.personal_wake = True
            with self.subTest(custom=bool(directory)), patch.object(sys, "platform", "win32"), patch.dict(
                os.environ, {"SKYUSE_STUDIO_HEARD": "1", "FREEFALL_MODELS_DIR": directory}, clear=True
            ):
                voice.configure(opts)
                self.assertEqual(opts.isolated_audio, not directory)
                self.assertEqual(os.environ["FREEFALL_MODELS_DIR"], directory)

    def test_explicit_input_requires_both_session_arguments(self):
        parser = argparse.ArgumentParser(allow_abbrev=False)
        voice.add_arguments(parser)
        opts = parser.parse_args(["--mic-device", "0", "--mic-device-key", "f" * 64])
        opts.mic = True
        with patch.dict(os.environ, {}, clear=True):
            voice.configure(opts)
            self.assertEqual(os.environ["SKYUSE_MIC_DEVICE"], "0")
            for index, key in ((0, None), (None, "f" * 64), (True, "f" * 64),
                               (0, "a" * 63), (0, "g" * 64), (0, "F" * 64)):
                opts.mic_device, opts.mic_device_key = index, key
                with self.assertRaisesRegex(ValueError, "invalid_microphone"):
                    voice.configure(opts)

    def test_reject_unsafe_and_out_of_range_preferences(self):
        for field, values in {"word": ("Stopp", "A", "A B C D E F", "Hi\nHi", "x" * 41),
                              "answer": ("<speak>Hello</speak>", "[[rate 2]]", "x" * 101),
                              "name": ("Name\rOther",), "rate": (-7, 7, True), "volume": (0, 101),
                              "wait": (2, 31, 4.5), "hear": ("xx",), "mode": ("always",)}.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    replace(JARVIS, **{field: value})


class VoicePreferences(unittest.TestCase):
    def test_newly_reserved_names_keep_the_muted_preference(self):
        old={**asdict(JARVIS),"word":"Warte stopp","mode":"off"}
        got=self.load(json.dumps(old).encode())
        self.assertEqual(got,replace(JARVIS,word=voice.Voice.word,mode="off"))

    def test_voice_profile_without_variant_still_loads(self):
        old = asdict(JARVIS)
        old.pop("alternate")
        self.assertEqual(self.load(json.dumps(old).encode()), JARVIS)
        updated = replace(JARVIS, alternate="Javis")
        self.assertEqual(self.load(json.dumps(asdict(updated)).encode()), updated)

    def setUp(self):
        self.path = Mock()
        self.info = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_nlink=1, st_size=0, st_dev=1, st_ino=2)
        self.path.stat.return_value = self.path.lstat.return_value = self.info
        self.path.is_file.return_value = True
        self.enterContext(patch.object(voice, "settings_path", return_value=self.path))
        self.enterContext(patch.object(voice, "_check_path"))
        self.tmp_path = self.enterContext(patch.object(voice, "Path")).return_value
        self.open_file = self.enterContext(patch.object(voice.os, "fstat", return_value=self.info))
        self.temp = self.enterContext(patch.object(voice.tempfile, "NamedTemporaryFile"))
        self.replace = self.enterContext(patch.object(voice.os, "replace"))

    def load(self, raw):
        self.info.st_size = len(raw)
        stream = io.BytesIO(raw)
        stream.fileno = lambda: 42
        self.path.open.return_value = stream
        return voice.load()

    def test_atomic_save_keeps_only_voice_preferences_and_round_trips_utf8(self):
        settings = replace(JARVIS, answer="Ja, ich höre.", name="Stimme Ä")
        voice.save(settings)
        self.temp.assert_called_once_with(dir=self.path.parent, prefix=".live-voice-",
                                          suffix=".tmp", delete=False)
        self.replace.assert_called_once()
        self.assertIs(self.replace.call_args.args[1], self.path)
        raw = self.temp.return_value.__enter__.return_value.write.call_args.args[0]
        self.assertEqual(json.loads(raw), asdict(settings))
        self.assertEqual(set(json.loads(raw)), {"word", "answer", "hear", "language", "name",
                                               "rate", "volume", "wait", "mode", "alternate"})
        self.assertEqual(self.load(raw), settings)
        with self.assertRaises(ValueError):
            voice.save({"mic": True, "full_access": True})

    def test_legacy_italian_wake_phrase_only_replaces_the_reserved_word(self):
        settings = replace(JARVIS, word="SkyUse", language="it", volume=12, mode="off")
        for word in ("Interrompi", "INTERROMPI"):
            self.assertEqual(self.load(json.dumps({**asdict(settings), "word": word}).encode()), settings)
        self.replace.assert_not_called()

    def test_extended_reply_preferences_round_trip_with_german_input_hint(self):
        for lang in ("sv", "ja", "ar"):
            with self.subTest(lang=lang):
                settings = voice.Voice(language=lang, hear="de")
                voice.save(settings)
                raw = self.temp.return_value.__enter__.return_value.write.call_args.args[0]
                restored = self.load(raw)
                self.assertEqual(restored, settings)
                self.assertEqual(voice.Voice.from_options(options(restored)), settings)

    def test_malformed_oversized_and_capability_fields_revert_to_defaults(self):
        valid = asdict(JARVIS)
        for raw in (b"{", b"\xff", b"[]", b"{}", json.dumps(valid).encode().ljust(2049),
                    json.dumps({**valid, "mic_device": 1, "full_access": True}).encode(),
                    json.dumps({**valid, "language": "sv", "hear": "sv"}).encode(),
                    json.dumps({**valid, "volume": True}).encode(),
                    json.dumps({**valid, "word": "Stopp"}).encode(),
                    json.dumps(valid).encode()[:-1] + b', "word": "Duplicate"}'):
            with self.subTest(raw=raw[:32]):
                self.assertEqual(self.load(raw), voice.Voice())
        self.replace.assert_not_called()

    def test_file_identity_swap_and_failed_replace_do_not_leak_a_temporary_file(self):
        self.open_file.return_value = SimpleNamespace(st_dev=1, st_ino=3)
        self.assertEqual(self.load(json.dumps(asdict(JARVIS)).encode()), voice.Voice())
        self.replace.side_effect = OSError("fixture")
        with self.assertRaises(OSError):
            voice.save(JARVIS)
        self.tmp_path.unlink.assert_called_once_with(missing_ok=True)

    def test_redirected_or_multiply_linked_settings_are_never_read_or_replaced(self):
        for mode, links in ((stat.S_IFLNK, 1), (stat.S_IFREG, 2)):
            with self.subTest(mode=mode, links=links):
                self.info.st_mode, self.info.st_nlink = mode, links
                self.assertEqual(self.load(json.dumps(asdict(JARVIS)).encode()), voice.Voice())
                self.path.open.assert_not_called()
                with self.assertRaises(ValueError):
                    voice.save(JARVIS)
        self.replace.assert_not_called()


if __name__ == "__main__":
    unittest.main()
