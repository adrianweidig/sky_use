"""Exercise the path a person takes to train, test, disable and forget a wake phrase."""
import json
import os
from pathlib import Path
import queue
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter as tk
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

import skyuse_listen
from skydive_pipeline import live_voice, studio_i18n, studio_listen, studio_pattern, wake_store


LOCAL = {"enabled": True, "local_stt": True}


class PatternPlan(unittest.TestCase):
    def test_acoustic_choice_has_its_own_scope_and_no_text_alias(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        for mode in ("replies", "off"):
            voice = live_voice.Voice(word="Aurora", alternate="Aurorra", mode=mode)
            plan = studio_listen.listen_plan(platform="win32", companion=LOCAL, stt="parakeet:v3", voice=voice,
                                              personal=True)
            opts = skyuse_listen.arguments(plan.args[1:])
            self.assertTrue(opts.personal_wake)
            self.assertFalse(opts.full_access or opts.apply or opts.activate or opts.wake_alternate)
            self.assertIn("only after activation", plan.disclosure)
            self.assertNotIn("Aurorra", plan.disclosure)
            self.assertIn("Aurora", plan.disclosure)


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Requires isolated Xvfb")
class PatternWindow(unittest.TestCase):
    def setUp(self):
        import skyuse_studio
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        self.voice = live_voice.Voice(word="Aurora", answer="I'm listening.")
        self.enterContext(patch.object(live_voice, "load", return_value=self.voice))
        self.saved = self.enterContext(patch.object(live_voice, "save"))
        self.has = self.enterContext(patch.object(wake_store, "has", return_value=False))
        self.enterContext(patch.object(wake_store, "exists", return_value=False))
        self.enterContext(patch.object(studio_pattern.messagebox, "askyesno", return_value=True))
        self.forgot = self.enterContext(patch.object(wake_store, "forget"))
        self.root = tk.Tk()
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc)
        self.addCleanup(self.root.destroy)
        self.runner = Mock(side_effect=lambda *a, **k: SimpleNamespace(events=queue.SimpleQueue(), stop=Mock()))
        self.s = s = skyuse_studio.Studio(self.root, platform="win32", runner=self.runner, auto_status=False)
        s.companion = LOCAL
        s.live.device, s.live.device_key, s.live.device_name = 0, "a"*64, "Studio mic"
        s.ask = Mock(return_value=False)
        s.go("listen")
        self.root.update()
        self.fields = s.listener.profile

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def open(self):
        self.fields.learn.invoke()
        self.root.update()
        p = self.s.listener.pattern
        self.assertIsNotNone(p)
        return p

    def steps(self, p, *chunks):
        for chunk in chunks:
            p.job.events.put(chunk)
        p.top.after_cancel(p.timer)
        p.poll()
        self.root.update()

    def test_learn_and_test_are_explicit_and_never_grant_access(self):
        p = self.open()
        self.runner.assert_not_called()
        p.begin.invoke()
        self.root.update()
        self.runner.assert_called_once_with(["voice", "--learn-wake", "--stdio", "--mic-device", "0",
                                              "--mic-device-key", "a"*64], test_word="Aurora")
        self.s.listener.submit()
        self.s.ask.assert_not_called()
        self.steps(p, ("out", '{"coun'), ("out", 't":0}\n{"retry":0}\n'))
        self.assertIn("repeat", p.status["text"])
        self.steps(p, ("out", "".join(json.dumps(dict(count=n))+"\n" for n in range(1,6))))
        self.assertEqual(p.count["text"], "5 / 5")
        self.steps(p, ("out", '{"more":5}\n'))
        self.assertEqual(p.count["text"], "5 / 10")
        self.assertIn("Five more", p.status["text"])
        self.steps(p, ("out", "".join(json.dumps(dict(count=n))+"\n" for n in range(6,11))))
        self.has.return_value = True
        self.steps(p, ("out", '{"result":"learned"}\n'), ("done", 0))
        self.assertTrue(self.fields.uses_pattern(self.voice))
        self.assertTrue(p.test.winfo_ismapped())
        p.test.invoke()
        self.assertIn("--check-pattern", self.runner.call_args.args[0])
        self.steps(p, ("out", '{"count":0}\n{"result":"matched"}\n'), ("done",0))
        self.assertIn("Recognized", p.status["text"])
        p.use.invoke()
        self.assertFalse(self.fields.uses_pattern(self.voice))
        self.assertFalse(self.s.listener.full.get())
        self.has.return_value = False
        p.remove.invoke()
        self.forgot.assert_called_once()
        p.close()
        self.root.update()
        self.assertIsNone(self.s.listener.pattern)
        self.saved.assert_not_called()

    def test_validated_five_examples_complete_training(self):
        p = self.open()
        p.begin.invoke()
        self.has.return_value = True
        self.steps(p, ("out", "".join(json.dumps(dict(count=n))+"\n" for n in range(6))),
                   ("out", '{"result":"learned"}\n'), ("done", 0))
        self.assertTrue(self.fields.uses_pattern(self.voice))
        self.assertEqual(p.count["text"], "5 / 5")

    def test_escape_and_unmap_interrupt_only_our_job(self):
        p = self.open()
        p.begin.invoke()
        job = p.job
        p.top.withdraw()
        self.root.update()
        p.close()
        job.stop.assert_called_once()
        self.steps(p, ("done",1))
        self.assertIsNone(self.s.listener.pattern)
        self.assertFalse(self.fields.enrolled)

    def test_invalid_packet_cannot_be_a_draft_or_advance_progress(self):
        p = self.open()
        p.begin.invoke()
        self.steps(p, ("out", '{"count":10,"draft":"never"}\n'))
        p.job.stop.assert_called_once()
        self.steps(p, ("done", 0))
        self.assertFalse(self.fields.enrolled)
        self.assertFalse(self.s.listener.draft)
        p.close()

    def test_refused_save_does_not_open_microphone(self):
        self.fields.word.set("North Star")
        self.fields.learn.invoke()
        self.assertIsNone(self.s.listener.pattern)
        self.s.ask.assert_called_once()
        self.runner.assert_not_called()
        self.saved.assert_not_called()

    def test_silent_command_prompt_waits_for_first_audio_packet(self):
        listener = self.s.listener
        listener.running_personal = True
        for stage in ("awake", "opening", "listening"):
            listener._status("listening", dict(mic_stage=stage, awaiting_command=True, mic=stage=="listening"))
            self.assertEqual(listener.state["text"], "Speak your command now" if stage=="listening" else "Starting microphone")
