"""Exercise actual Studio memory controls in an isolated Linux display."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "scripts"))


@unittest.skipUnless(sys.platform == "linux" and os.getenv("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Use a dedicated Xvfb display.")
class StudioMemory(unittest.TestCase):
    def setUp(self):
        import skyuse_studio as studio
        from skydive_pipeline import studio_i18n as i18n
        self.addCleanup(i18n.set_language, i18n.language())
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"XDG_STATE_HOME": str(root)}))
        i18n.set_language("en")
        self.root = studio.tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc)
        self.app = studio.Studio(self.root, auto_status=False)
        self.root.update()
        self.app.go("memory")
        self.app.ask = lambda *args: True
        self.root.update()

    def button(self, text):
        from skydive_pipeline.studio_theme import Button
        def walk(parent):
            for w in parent.winfo_children():
                if isinstance(w, Button) and w.text == text:
                    yield w
                yield from walk(w)
        button, = walk(self.app.panel)
        self.assertTrue(button.winfo_ismapped())
        self.assertTrue(button.enabled)
        self.assertGreaterEqual(button.winfo_width(), button.face.measure(button.text))
        button.command()
        self.root.update()
        self.assertFalse(self.errors, self.errors)

    def test_enable_edit_find_forget_pause(self):
        from skydive_pipeline import memory_store as db
        self.assertFalse(db.path().exists())
        self.button("Enable")
        with patch("tkinter.simpledialog.askstring", return_value="Practice with the editor"):
            self.button("+ Note")
        db.verified("studio", "ocr")
        self.app.memory_query.set("Practice")
        self.button("Search")
        tree = self.app.memory_tree
        item, = tree.get_children()
        tree.selection_set(item)
        self.root.update()
        with patch("tkinter.messagebox.showinfo") as show:
            self.button("Read")
            self.assertEqual(show.call_args.args[1], "Practice with the editor")
        self.button("Forget")
        self.assertEqual(len(self.app.memory_tree.get_children()), 1)
        self.app.change_language("de")
        self.root.update()
        self.button("Pausieren")
        self.assertFalse(db.status()["enabled"])
        self.button("Einschalten")
        self.assertTrue(db.status()["enabled"])
        self.assertEqual(db.status()["notes"], 1)


if __name__ == "__main__":
    unittest.main()
