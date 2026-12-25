"""Exercise the nickname editor with an isolated Tk display and local fixture registrations."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "GUI tests require an isolated Xvfb display")
class NicknameTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from skydive_pipeline import learning
        from skydive_pipeline.studio_nicknames import Nicknames
        from skydive_pipeline.studio_theme import Theme
        self.learning = learning
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"XDG_STATE_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(learning._load.cache_clear)
        data = [dict(name="Neutral Editor", kind="installed", target="", aliases=["Brand"]),
                dict(name="Fixture Player", kind="installed", target="", aliases=[])]
        with patch.object(learning.app_inventory, "inventory", return_value=(data, [])):
            learning.scan()
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc)
        self.refresh = Mock()
        item = learning.find("Brand")["matches"][0]
        self.dialog = Nicknames(self.root, Theme(self.root), item, self.refresh)
        self.root.update()

    def test_edit_and_forget_refreshes_once(self):
        dialog = self.dialog
        self.assertFalse(dialog.add.enabled or dialog.remove.enabled)
        dialog.value.set("Schreiben")
        self.assertTrue(dialog.add.enabled)
        dialog.save()
        self.assertEqual(self.learning.find("Schreiben")["matches"][0]["id"], dialog.item)
        dialog.value.set("Fixture Player")
        dialog.save()
        self.assertEqual(dialog.labels, ["Schreiben"])
        dialog.tree.selection_set("0")
        self.root.update()
        self.assertTrue(dialog.remove.enabled)
        dialog.forget()
        self.assertEqual(self.learning.nicknames(dialog.item)["nicknames"], [])
        self.assertTrue(self.learning.find("Brand")["matches"])
        self.refresh.assert_not_called()
        dialog.close()
        self.refresh.assert_called_once_with()
        self.assertFalse(self.errors)

    def test_invalid_or_stale_entry_never_rebinds(self):
        dialog = self.dialog
        dialog.value.set("not/a/name")
        dialog.save()
        self.assertFalse(dialog.changed)
        self.learning.clear(confirm=True)
        dialog.value.set("Notes")
        dialog.save()
        dialog.close()
        self.refresh.assert_not_called()
        self.assertFalse(self.learning.status()["enabled"])
        self.assertFalse(self.errors)
