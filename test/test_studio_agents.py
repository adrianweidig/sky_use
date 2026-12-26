"""Local profiles and an optional isolated Studio test. Never use a real clipboard."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

try:
    import tkinter as tk
except ImportError as exc:
    raise unittest.SkipTest("The optional Studio tests require Tk.") from exc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import mcp_profiles, studio_agents as agents, studio_i18n as i18n


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=tmp, USERPROFILE=tmp, XDG_STATE_HOME=tmp,
                                     APPDATA=tmp, LOCALAPPDATA=tmp))
        self.home = Path(tmp) / "Test Gerät" / "SkyUse"
        self.enterContext(patch.object(agents, "ROOT", self.home))
        self.python = self.home / "pipeline-venv" / agents.PY
        self.script = self.home / "scripts" / "skytools.py"
        for path in (self.python, self.script):
            path.parent.mkdir(parents=True)
            path.touch()
        self.launcher = mcp_profiles.launcher(self.python, self.script)


class LocalProfiles(Fixture):
    def test_all_destinations_and_sections_match_the_cli(self):
        self.assertEqual(tuple(agents.DESTINATIONS), mcp_profiles.CLIENTS)
        for client in mcp_profiles.CLIENTS:
            with self.subTest(client=client):
                section, text = agents.configuration(client)
                config = json.loads(text)
                self.assertEqual(config, mcp_profiles.profile(client, self.launcher))
                for key in section.split(" › "):
                    config = config[key]
                self.assertEqual(list(config), ["skyuse"])
        self.assertEqual({p for p in self.home.rglob("*") if p.is_file()}, {self.python, self.script})

    def test_missing_local_launcher_or_script_cannot_be_copied(self):
        for path in (self.python, self.script):
            path.unlink()
            self.assertIsNone(agents.configuration("vscode")[1])
            path.touch()
        with self.assertRaises(ValueError):
            agents.configuration("unknown")


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Use an isolated Xvfb container only")
class AgentWindow(Fixture):
    def setUp(self):
        super().setUp()
        import skyuse_studio
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("de")
        self.enterContext(patch.object(tk.Misc, "clipboard_get", side_effect=AssertionError("clipboard read")))
        self.clear = self.enterContext(patch.object(tk.Misc, "clipboard_clear"))
        self.write = self.enterContext(patch.object(tk.Misc, "clipboard_append"))
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc)
        self.runner = Mock(side_effect=AssertionError("unexpected child"))
        self.app = skyuse_studio.Studio(self.root, runner=self.runner, platform="win32", auto_status=False)
        self.root.geometry("%dx%d" % self.root.minsize())
        self.app.page = "settings"
        self.app.render()
        self.root.update()

    def tearDown(self):
        self.assertFalse(self.errors, self.errors)
        self.runner.assert_not_called()

    def open(self):
        dialogs = []
        dialog = agents.AgentDialog
        with patch.object(agents, "AgentDialog", side_effect=lambda app: dialogs.append(dialog(app))):
            self.app.agent_button.focus_force()
            self.root.update()
            self.app.agent_button.event_generate("<Return>")
            self.root.update()
        current, = dialogs
        self.assertIs(self.root.grab_current(), current.top)
        return current

    def test_keyboard_copy_and_escape_return_to_the_same_connection(self):
        dialog = self.open()
        for index, client in enumerate(mcp_profiles.CLIENTS):
            dialog.choice.current(index)
            dialog.choice.event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertEqual(dialog.file["text"], agents.DESTINATIONS[client][1])
            self.assertNotIn(str(self.home), dialog.note["text"])
            self.assertEqual(dialog.note["fg"], agents.MUTED)
        self.clear.assert_not_called()
        self.write.assert_not_called()
        dialog.choice.focus_force()
        self.root.update()
        dialog.choice.event_generate("<Tab>")
        self.root.update()
        self.assertIs(self.root.focus_get(), dialog.copy)
        dialog.copy.event_generate("<Return>")
        self.root.update()
        self.clear.assert_called_once_with()
        self.write.assert_called_once_with(agents.configuration("opencode")[1])
        self.assertEqual(dialog.note["fg"], agents.GREEN)
        dialog.copy.event_generate("<Escape>")
        self.root.update()
        self.assertIsNone(self.root.grab_current())
        self.assertEqual(self.app.page, "settings")
        self.assertIs(self.root.focus_get(), self.app.agent_button)

    def test_copy_failure_and_vanished_installation_remain_local(self):
        self.clear.side_effect = tk.TclError("fixture")
        dialog = self.open()
        dialog.copy.invoke()
        self.assertEqual(dialog.note["fg"], agents.WARN)
        self.assertNotIn("fixture", dialog.note["text"])
        self.script.unlink()
        dialog.copy.invoke()
        self.assertFalse(dialog.copy.enabled)
        self.clear.assert_called_once()
        self.write.assert_not_called()

    def test_minimum_window_and_language_changes_keep_the_settings_layout(self):
        before = self.root.minsize()
        for language in i18n.LANGUAGES:
            with self.subTest(language=language):
                i18n.set_language(language)
                self.app.render()
                self.root.update()
                button = self.app.agent_button
                self.assertGreater(button.winfo_x(), self.app.title.winfo_width())
                self.assertLess(button.winfo_y() + button.winfo_height(), self.app.subtitle.winfo_y())
                self.assertLess(button.winfo_x() + button.winfo_width(), self.app.state.winfo_x())
                dialog = self.open()
                self.assertLess(dialog.top.winfo_width(), self.root.winfo_width())
                self.assertLess(dialog.top.winfo_height(), self.root.winfo_height())
                dialog.close()
        self.assertEqual(self.root.minsize(), before)
        self.app.go("task")
        self.assertIsNone(self.app.agent_button)
        self.clear.assert_not_called()
        self.write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
