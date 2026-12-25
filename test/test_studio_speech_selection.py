"""The chosen speech engine survives restarts without a download or a hidden fallback."""
from pathlib import Path
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter as tk
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc
from skydive_pipeline import studio_choices, studio_i18n, studio_recognizer
from skydive_pipeline.studio_theme import Button


class RecognizerSelection(unittest.TestCase):
    def test_explicit_missing_choice_offers_download_and_never_uses_another(self):
        choice = Mock()
        choice.get.return_value = "canary:180m-flash"
        s = SimpleNamespace(stt=choice, job=None, closing=False, note=Mock(), install_speech=Mock(),
                            companion={"enabled": True, "local_stt": True},
                            _local_scan=SimpleNamespace(pending=False,
                                result=SimpleNamespace(local_stt=True, speech_models=["parakeet:v3"])))
        self.assertEqual(studio_choices.speech_step(s), "choose")
        with patch.object(studio_recognizer, "save", side_effect=ValueError("private")) as save:
            self.assertFalse(studio_choices.select_speech(s, "https://example.invalid"))
            save.assert_not_called()
            self.assertTrue(studio_choices.select_speech(s, "canary:180m-flash"))
            save.assert_called_once_with("canary:180m-flash")
            self.assertNotIn("private", str(s.note.call_args))
        self.assertEqual(studio_choices.speech_step(s), "download")
        s.install_speech.assert_not_called()
        s.stt.set.assert_called_once_with("canary:180m-flash")
        studio_choices.setup_speech(s)
        s.install_speech.assert_called_once_with()


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Requires isolated Xvfb")
class RecognizerWindow(unittest.TestCase):
    def test_selection_reopens_in_a_fresh_studio_and_reset_removes_only_the_selection(self):
        import skyuse_studio
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("de")
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        file = tmp / "studio-recognizer.json"
        self.enterContext(patch.object(studio_recognizer, "path", return_value=file))
        work = Mock(side_effect=AssertionError("Selection alone never installs, listens or runs a task."))
        for expected in ("parakeet:v3", "canary:180m-flash"):
            root = tk.Tk()
            try:
                errors = []
                root.report_callback_exception = lambda *exc: errors.append(exc)
                s = skyuse_studio.Studio(root, platform="win32", runner=work, auto_status=False)
                root.update()
                self.assertEqual(s.stt.get(), expected)
                if expected == "parakeet:v3":
                    studio_choices.change_speech(s)
                    root.update()
                    dialog = root.grab_current()
                    def children(w):
                        for child in w.winfo_children():
                            yield child
                            yield from children(child)
                    target, = [b for b in children(dialog) if isinstance(b, Button) and b.text == "Canary Flash"]
                    self.assertFalse(file.exists())
                    target.invoke()
                    root.update()
                    self.assertEqual(studio_recognizer.load(), "canary:180m-flash")
                else:
                    s.defaults()
                    self.assertFalse(file.exists())
                    self.assertEqual(s.stt.get(), "parakeet:v3")
                self.assertFalse(errors, errors)
                work.assert_not_called()
            finally:
                root.destroy()
