"""Voluntary review stays local and is separate from the direct command path."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.voice_suggestions import Suggestion, apply_selected, suggestions


class SuggestionTests(unittest.TestCase):
    def test_single_typo_and_unique_transposition(self):
        for misspelling in ("Kubernets", "Kubernetess", "Kubernates", "Kuberntees"):
            with self.subTest(word=misspelling):
                text = "Notiz für " + misspelling + "."
                result = suggestions(text, ("Kubernetes", "SkyUse"))
                self.assertEqual(len(result), 1)
                self.assertNotIn(misspelling, repr(result[0]))
                self.assertEqual(apply_selected(text, result), "Notiz für Kubernetes.")
        self.assertFalse(suggestions("Über Kubernetes", ("Kubernetes", "Kubernetis")))
        self.assertFalse(suggestions("Titel Juliaa", ("Julian", "Julias")))
        self.assertFalse(suggestions("Titel Juli", ("Julie",)))

    def test_a_sentence_starts_with_a_possible_instruction(self):
        words = ("receive",)
        self.assertFalse(suggestions("Draft is ready. recieve this", words))
        draft = "Draft is ready. Please recieve this"
        self.assertEqual(apply_selected(draft, suggestions(draft, words)),
                         "Draft is ready. Please receive this")

    def test_no_addresses_commands_targets_or_paths(self):
        for draft in (
            "E-Mail an Kubernets", "Outlook an Kubernets", "Empfänger Kubernets",
            "A Kubernets@example.invalid", "See example.invalid and Kubernets",
            "Save /tmp/Kubernets", "Open Kubernets", "Klicke Kubernets", "Premi Kubernets",
            "Titel „über Kubernets“", 'Titel "Kubernets"', "Titel <Kubernets>",
            "Kubernets jetzt", "Test.\nKubernets jetzt", "Titel Kubernets-Name",
            "T" * 1024 + " Kubernets",
        ):
            with self.subTest(draft=draft):
                self.assertFalse(suggestions(draft, ("Kubernetes",)))

    def test_only_selected_valid_and_nonoverlapping_spans(self):
        draft = "Ideen für Kubernets und SkyUs."
        items = suggestions(draft, ("Kubernetes", "SkyUse"))
        self.assertEqual(len(items), 2)
        self.assertEqual(apply_selected(draft, items[1:]), "Ideen für Kubernets und SkyUse.")
        self.assertEqual(apply_selected(draft, items), "Ideen für Kubernetes und SkyUse.")
        self.assertEqual(apply_selected("A " + draft, items), "A " + draft)
        for group in ((), items[::-1], items * 2, [Suggestion(0, "Ideen", "Delete")]):
            self.assertEqual(apply_selected(draft, group), draft)
        self.assertEqual(len(suggestions("Titel " + "SkyUs " * 20, ("SkyUse",))), 5)


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Requires the isolated Studio Xvfb fixture")
class WordBookTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import skyuse_studio
        from skydive_pipeline import studio_i18n, studio_words, voice_words
        self.ui, self.words = studio_words, voice_words
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "voice-words.json"
        self.enterContext(patch.object(voice_words, "path", return_value=self.file))
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("de")
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc)
        self.runner = Mock(side_effect=AssertionError("Review cannot run a job"))
        self.s = skyuse_studio.Studio(self.root, platform="win32", runner=self.runner, auto_status=False)
        self.s.go("task")
        self.root.update()

    def tearDown(self):
        self.runner.assert_not_called()
        self.assertFalse(self.errors, self.errors)

    def test_save_validate_clear_cancel_and_restore_parent(self):
        self.root.grab_set()
        w = self.ui.edit(self.s, self.root)
        self.root.update()
        self.assertFalse(w.confirm.enabled)
        self.assertEqual(w.grab_current(), w)
        w.field.insert("1.0", "x" * 65)
        self.root.update()
        self.assertFalse(w.confirm.enabled)
        w.field.replace("1.0", "end-1c", "SkyUse\nKubernetes")
        self.root.update()
        self.assertTrue(w.confirm.enabled)
        w.field.focus_force()
        self.root.update()
        w.field.event_generate("<Control-s>")
        self.root.update()
        self.assertFalse(w.winfo_exists())
        self.assertEqual(self.words.read(), ("SkyUse", "Kubernetes"))
        self.assertEqual(self.root.grab_current(), self.root)
        w = self.ui.edit(self.s, self.root)
        w.clear.invoke()
        self.root.update()
        w.field.focus_force()
        self.root.update()
        w.field.event_generate("<Escape>")
        self.root.update()
        self.assertFalse(w.winfo_exists())
        self.assertTrue(self.file.is_file())
        w = self.ui.edit(self.s, self.root)
        w.clear.invoke()
        self.root.update()
        w.save()
        self.assertFalse(self.file.exists())

    def test_edit_then_select_one_correction_and_undo(self):
        self.s.editor.insert("1.0", "Infos zu Kubernets und SkyUs")
        w = self.ui.review(self.s)
        self.root.update()
        w.field.insert("1.0", "Kubernetes\nSkyUse")
        self.root.update()
        w.save()
        self.root.update()
        self.assertEqual(len(w.rows), 2)
        self.assertFalse(w.confirm.enabled)
        w.rows[0][2].invoke()
        self.root.update()
        self.assertTrue(w.confirm.enabled)
        w.confirm.invoke()
        self.root.update()
        self.assertEqual(self.s.editor.get("1.0", "end-1c"), "Infos zu Kubernetes und SkyUs")
        self.s.editor.edit_undo()
        self.assertEqual(self.s.editor.get("1.0", "end-1c"), "Infos zu Kubernets und SkyUs")

    def test_scrollbar_appears_only_for_an_overflowing_list(self):
        w = self.ui.edit(self.s, self.root)
        self.root.update()
        self.assertFalse(w.scroll.winfo_ismapped())
        w.field.insert("1.0", "\n".join(f"Item {i}" for i in range(64)))
        self.root.update()
        self.assertTrue(w.scroll.winfo_ismapped())
        w.field.yview_moveto(1)
        w.clear.invoke()
        self.root.update()
        self.assertFalse(w.scroll.winfo_ismapped())
        w.close()
        name = "W" * 48
        self.words.save([name])
        self.s.editor.insert("1.0", "Namen " + ("W" * 47 + " ") * 5)
        w = self.ui.review(self.s)
        self.root.update()
        self.assertEqual(len(w.rows), 5)
        self.assertLessEqual(w.winfo_height(), self.s.t.d(720))
        self.assertTrue(w.confirm.winfo_ismapped())
        w.close()

    def test_concurrent_file_change_invalid_file_and_stale_task(self):
        w = self.ui.edit(self.s, self.root)
        w.field.insert("1.0", "Kubernetes")
        self.root.update()
        self.words.save(["SkyUse"])
        w.save()
        self.assertFalse(w.confirm.enabled)
        self.assertEqual(self.words.read(), ("SkyUse",))
        w.close()
        self.s.editor.insert("1.0", "Frage zu SkyUs")
        w = self.ui.review(self.s)
        w.rows[0][2].invoke()
        self.s.editor.insert("end", " 2")
        w.save()
        self.assertFalse(w.confirm.enabled)
        self.assertEqual(self.s.editor.get("1.0", "end-1c"), "Frage zu SkyUs 2")
        w.close()
        self.file.write_bytes(b"broken")
        w = self.ui.edit(self.s, self.root)
        self.root.update()
        self.assertFalse(w.confirm.enabled)
        self.assertEqual(str(w.field["state"]), "disabled")
        w.save()
        w.close()
        self.assertEqual(self.file.read_bytes(), b"broken")

    def test_only_inactive_listening_draft_can_be_reviewed(self):
        self.words.save(["Kubernetes"])
        self.s.go("listen")
        self.root.update()
        p = self.s.listener
        p.draft = "Test zu Kubernets"
        p._display_draft()
        self.root.update()
        self.assertTrue(p.word_check.winfo_ismapped())
        self.s.job = object()
        self.assertIsNone(self.ui.review(self.s, listener=p))
        self.s.job = None
        w = self.ui.review(self.s, listener=p)
        self.root.update()
        w.rows[0][2].invoke()
        w.save()
        self.root.update()
        self.assertEqual(p.draft, "Test zu Kubernetes")
        self.assertEqual(p.preview.get("1.0", "end-1c"), p.draft)
        self.assertEqual(str(p.preview["state"]), "disabled")
        p.discard()
        self.root.update()
        self.assertFalse(p.word_check.winfo_ismapped())
