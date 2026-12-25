"""Startup is an explicit page choice. No device or desktop grants survive."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import companion_preferences as prefs


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(sys, "platform", "linux"))
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=str(state)))
        self.path = state / "SkyUse" / "studio-startup.json"

    def test_only_explicit_page_selection_is_saved(self):
        self.assertFalse(prefs.open_live_page())
        self.assertFalse(self.path.exists())
        for enabled in (True, False):
            self.assertTrue(prefs.set_live_page(enabled))
            self.assertEqual(prefs.open_live_page(), enabled)
            self.assertEqual(json.loads(self.path.read_bytes()), {"page": "live" if enabled else "task"})
        with self.assertRaises(ValueError):
            prefs.set_live_page("active")

    def test_invalid_or_redirected_preferences_do_not_trigger_live(self):
        self.path.parent.mkdir()
        for data in (b'{', b'{"page":"live","mic":true}', b'{"page":"live"}' + b' ' * 129):
            self.path.write_bytes(data)
            self.assertFalse(prefs.open_live_page())
        self.assertFalse(prefs.set_live_page(True))
        with patch.dict(os.environ, XDG_STATE_HOME="relative"):
            self.assertFalse(prefs.set_live_page(True))
        if os.name == "posix":
            other = self.path.with_name("another")
            other.write_bytes(b'{"page":"live"}')
            self.path.unlink()
            self.path.symlink_to(other)
            self.assertFalse(prefs.open_live_page())
            self.assertFalse(prefs.set_live_page(False))
            self.assertEqual(other.read_bytes(), b'{"page":"live"}')

    def test_standard_settings_directory_on_each_supported_platform(self):
        path = self.path.parents[1]
        with patch.object(sys, "platform", "win32"), patch.dict(os.environ, LOCALAPPDATA=str(path)):
            self.assertEqual(prefs._path(), self.path)
        with patch.object(sys, "platform", "darwin"), patch.object(Path, "home", return_value=path):
            self.assertEqual(prefs._path(), path / "Library/Application Support/SkyUse/studio-startup.json")
