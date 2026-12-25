"""Silent tutorial checks. The optional layout check requires the isolated Linux fixture."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter as tk
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

from skydive_pipeline import studio_i18n, studio_tutorial as ui


def button(parent, theme, text, command, **options):
    control = Mock(enabled=True, text=text)
    control.set_enabled.side_effect = lambda value: setattr(control, "enabled", value)
    control.invoke.side_effect = lambda: command() if control.enabled else None
    return control


class TutorialListeningTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        self.enterContext(patch.object(tk, "StringVar"))
        self.enterContext(patch.object(tk, "Frame"))
        self.enterContext(patch.object(ui, "Button", side_effect=button))
        # No Live instance, listening controller, audio or user profile.
        self.s = SimpleNamespace(root=object(), d=lambda n: n, t=Mock(), card=Mock(), row=Mock(),
                                 note=Mock(), go=Mock(), run=Mock(), runner=Mock(), draft="Keep this",
                                 hosted=Mock(), activate=Mock(), mode=ui.spec.LIVE, source=ui.spec.MIC)
        self.s.t.label.side_effect = lambda *a, **k: Mock()
        self.lesson = ui.Tutorial(self.s)
        self.s.render = self.lesson.render
        self.lesson.step = 6
        self.s.render()

    def tearDown(self):
        self.s.run.assert_not_called()
        self.s.runner.assert_not_called()
        self.assertEqual(self.s.draft, "Keep this")

    def test_six_lesson_finish_still_goes_directly_to_a_dry_task(self):
        p = self.lesson
        self.assertEqual(len(ui.lessons()), 6)
        self.assertEqual(p.listen_button.text, "Practice listening mode")
        self.assertFalse(p.simulating)
        p.next.invoke()
        self.s.go.assert_called_once_with("task")
        self.assertEqual((self.s.mode, self.s.source), (ui.spec.DRY, ui.spec.TEXT))
        self.s.hosted.set.assert_called_once_with(False)
        self.s.activate.set.assert_called_once_with(False)

    def test_wake_reply_request_and_stop_use_only_the_example(self):
        p = self.lesson
        for language, request, hint in (("en", "Open Sky Notes", "Draft only"),
                                        ("de", "Öffne Sky Notes", "Nur ein Entwurf")):
            with self.subTest(language=language):
                studio_i18n.set_language(language)
                self.s.render()
                p.listen_button.invoke()
                self.assertEqual((p.wake_button.text, p.request_button.text), ("Jarvis", request))
                self.assertFalse(p.request_button.enabled or p.next.enabled)
                p.draft_example()
                p.reply.configure.assert_not_called()
                p.draft_hint.configure.assert_not_called()
                p.wake_button.invoke()
                self.assertIn("Ja, Sir.", p.reply.configure.call_args.kwargs["text"])
                self.assertFalse(p.wake_button.enabled)
                self.assertTrue(p.request_button.enabled and p.simulating)
                p.wake_example()
                p.reply.configure.assert_called_once()
                p.request_button.invoke()
                self.assertIn(hint, p.draft_hint.configure.call_args.kwargs["text"])
                self.assertFalse(p.next.enabled or p.request_button.enabled)
                p.stop_button.invoke()
                self.assertTrue(p.solved and p.next.enabled)
                self.assertFalse(p.simulating or p.stop_button.enabled)
                p.back.invoke()
                self.assertEqual(p.step, 6)
        self.s.go.assert_not_called()
        self.s.hosted.set.assert_not_called()
        self.s.activate.set.assert_not_called()

    def test_early_escape_and_back_return_without_leaking_progress(self):
        p = self.lesson
        for before in (False, True):
            p.listen_button.invoke()
            if before:
                p.primary()
            p.stop()
            self.assertEqual(p.step, 6)
            self.assertFalse(p.solved or p.simulating)
        p.listen_button.invoke()
        p.primary()
        p.primary()
        p.back.invoke()
        p.listen_button.invoke()
        self.assertIs(p.check_button, p.wake_button)
        self.assertFalse(p.simulating or p.request_button.enabled)
        self.s.go.assert_not_called()

    def test_keyboard_sequence_finishes_without_opening_a_session(self):
        p = self.lesson
        p.listen_button.invoke()
        p.primary()
        p.primary()
        self.assertIs(p.check_button, p.stop_button)
        self.s.go.assert_not_called()
        p.stop()
        self.assertTrue(p.solved)
        p.primary()
        self.s.go.assert_called_once_with("task")
        self.assertEqual((p.step, self.s.mode, self.s.source), (6, ui.spec.DRY, ui.spec.TEXT))


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Requires the isolated Studio Xvfb fixture")
class ListeningLayoutTests(unittest.TestCase):
    def test_optional_buttons_fit_and_escape_ends_only_the_exercise(self):
        import skyuse_studio
        from skydive_pipeline import live_voice
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        self.enterContext(patch.object(live_voice, "load", return_value=live_voice.Voice()))
        root = tk.Tk()
        self.addCleanup(root.destroy)
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(exc)
        runner = Mock()
        s = skyuse_studio.Studio(root, runner=runner, auto_status=False)
        root.geometry(f"{s.d(1040)}x{s.d(710)}")
        s.go("tutorial")
        p = s.tutorial
        p.step = 6
        for lang in ("de", "en"):
            studio_i18n.set_language(lang)
            s.render()
            root.update()
            self.assertTrue(p.listen_button.winfo_viewable())
            p.listen_button.invoke()
            s.primary()
            s.primary()
            root.update()
            for w in (p.wake_button, p.reply, p.request_button, p.draft_hint, p.stop_button):
                self.assertTrue(w.winfo_viewable())
                self.assertGreaterEqual(w.winfo_height(), w.winfo_reqheight())
                self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth())
            s.stop()
            self.assertTrue(p.solved)
            self.assertFalse(s.live.mic.get() or s.listener.full.get() or s.job)
            p.back.invoke()
        runner.assert_not_called()
        self.assertFalse(errors)


if __name__ == "__main__":
    unittest.main()
