"""Protected planner dialog with inert widgets, an in-memory runner and synthetic receipts."""
from dataclasses import replace
import json
from pathlib import Path
import queue
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

from skydive_pipeline import protected_planner as host, studio_i18n as i18n, studio_protected as ui

TARGET = host.CHAT
BINDING = "a1" * 16
SUCCESS = dict(success=True, text=True, vision=True, binding=BINDING)
OUTPUT = json.dumps(SUCCESS) + "\n"


def button(parent, theme, text, cmd, **options):
    return Mock(text=text, command=cmd)


def job(args):
    return SimpleNamespace(events=queue.SimpleQueue(), stopping=False, stop=Mock())


class ProtectedDialogTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("en")
        self.current = self.enterContext(patch.object(host, "current", return_value=BINDING))
        self.key = self.enterContext(patch.object(host, "credentials", side_effect=AssertionError))
        self.window = self.enterContext(patch.object(ui.tk, "Toplevel"))
        self.window.return_value.winfo_reqwidth.return_value = 540
        self.window.return_value.winfo_reqheight.return_value = 320
        self.enterContext(patch.object(ui.tk, "Frame"))
        self.enterContext(patch.object(ui, "Button", side_effect=button))
        root = Mock()
        root.winfo_rootx.return_value = root.winfo_rooty.return_value = 0
        root.winfo_width.return_value = root.winfo_height.return_value = 800
        self.s = SimpleNamespace(root=root, d=int, t=Mock(), server_dialog=None, enabled=True,
                                 job=None, closing=False, platform="win32", discovered_local_target=TARGET,
                                 runner=Mock(side_effect=job), use_planner=Mock(), close=Mock())

    def tearDown(self):
        self.key.assert_not_called()

    def show(self):
        ui.open_dialog(self.s, TARGET)
        return self.s.server_dialog

    def finish(self, dialog, output=OUTPUT, code=0):
        runner = dialog.job
        runner.events.put(("err", "private diagnostic"))
        runner.events.put(("out", output[:19]))
        runner.events.put(("out", output[19:]))
        runner.events.put(("done", code))
        _, callback, scheduled = dialog.window.after.call_args.args
        self.assertIs(scheduled, runner)
        callback(scheduled)
        self.assertIsNone(dialog.output)

    def test_explicit_digits_check_then_explicit_task_or_live_selection(self):
        for page in ("task", "live"):
            self.s.use_planner.reset_mock()
            self.s.runner.reset_mock()
            self.current.reset_mock()
            d = self.show()
            labels = str(self.s.t.label.call_args_list)
            for expected in (TARGET.model, TARGET.url, "local sign-in", "generated number card", "screen"):
                self.assertIn(expected, labels)
            d.live.command()
            d.pilot.command()
            self.s.runner.assert_not_called()
            self.current.assert_not_called()
            d.check.command()
            d.check.command()
            d.live.command()
            self.s.runner.assert_called_once_with(["planner-check"])
            self.assertEqual(d.cancel.text, "Stop")
            self.finish(d)
            self.assertIsInstance(d.checked, host.Checked)
            self.s.use_planner.assert_not_called()
            for item in (d.pilot, d.live):
                item.set_enabled.assert_called_with(True)
            for hidden in (BINDING, "private diagnostic"):
                self.assertNotIn(hidden, str(d.message.configure.call_args_list))
            d.use("other")
            self.s.use_planner.assert_not_called()
            checked = d.checked
            action = d.pilot if page == "task" else d.live
            action.command()
            action.command()
            self.s.use_planner.assert_called_once_with(checked, page)
            self.assertIsNone(self.s.server_dialog)
            self.assertIsNone(d.checked)

    def test_wrong_target_busy_and_stale_dialog_cannot_replace_the_active_one(self):
        for other in (replace(TARGET, server="openai-compatible"), replace(TARGET, model="other"),
                      replace(TARGET, url="http://127.0.0.1:8001/v1")):
            ui.open_dialog(self.s, other)
        for flag, value in (("job", object()), ("enabled", False), ("closing", True),
                            ("discovered_local_target", None)):
            with patch.object(self.s, flag, value):
                self.show()
        self.window.assert_not_called()
        d = self.show()
        self.assertIs(self.show(), d)
        d.window.lift.assert_called_once()
        self.s.server_dialog = other = Mock()
        d.check.command()
        d.close(shutdown=True)
        self.s.runner.assert_not_called()
        self.s.close.assert_not_called()
        self.assertIs(self.s.server_dialog, other)

    def test_save_is_a_separate_checked_choice_without_a_navigation_destination(self):
        d = self.show()
        d.remember.command()
        self.s.use_planner.assert_not_called()
        d.start()
        self.finish(d)
        d.remember.set_enabled.assert_called_with(True)
        checked = d.checked
        d.remember.command()
        self.s.use_planner.assert_called_once_with(checked)
        self.assertIsNone(self.s.server_dialog)
        self.assertIsNone(d.checked)

    def test_malformed_failed_partial_and_oversized_receipts_are_inert(self):
        d = self.show()
        cases = [(OUTPUT, 1), ("[" * 1500, 0), (OUTPUT + " " * 4096, 0), ("null", 0),
                 ('{"success":false,' + OUTPUT[1:], 0), ("private diagnostic", 0)]
        for change in (dict(success=1), dict(text=False), dict(vision=None), dict(binding="1234"),
                       dict(binding="b" * 32), dict(error="private diagnostic")):
            cases.append((json.dumps({**SUCCESS, **change}), 0))
        for output, code in cases:
            with self.subTest(case=output[:45], code=code):
                d.start()
                self.finish(d, output, code)
                self.assertIsNone(d.checked)
                d.pilot.set_enabled.assert_called_with(False)
                self.assertNotIn("private diagnostic", str(d.message.configure.call_args))
                d.use("task")
        self.s.use_planner.assert_not_called()

    def test_changed_binding_and_failed_retest_revoke_selection(self):
        d = self.show()
        d.start()
        self.finish(d)
        self.current.return_value = "b" * 32
        d.use("live")
        self.assertIsNone(d.checked)
        self.current.return_value = BINDING
        d.start()
        self.finish(d)
        self.s.runner.side_effect = OSError("private diagnostic")
        d.start()
        self.assertIsNone(d.checked)
        self.assertNotIn("private diagnostic", str(d.message.configure.call_args))
        d.use("task")
        self.s.use_planner.assert_not_called()

    def test_stop_discards_already_queued_success_then_allows_a_new_check(self):
        d = self.show()
        d.start()
        old = d.job
        old.events.put(("out", OUTPUT))
        old.events.put(("done", 0))
        d.cancel.command()
        d.cancel.command()
        old.stop.assert_called_once()
        d.poll(old)
        self.current.assert_not_called()
        self.assertIsNone(d.checked)
        self.assertIs(self.s.server_dialog, d)
        d.start()
        d.poll(old)
        self.assertIsNot(old, d.job)
        self.finish(d)
        self.assertIsInstance(d.checked, host.Checked)

    def test_shutdown_waits_for_own_runner_and_releases_the_dialog_once(self):
        d = self.show()
        d.start()
        d.poll(d.job)
        d.close()
        d.close(shutdown=True)
        d.job.stop.assert_called_once()
        d.window.destroy.assert_not_called()
        self.s.close.assert_not_called()
        self.finish(d)
        d.close(shutdown=True)
        self.assertIsNone(self.s.server_dialog)
        d.window.grab_release.assert_called_once()
        d.window.destroy.assert_called_once()
        self.s.close.assert_called_once()
        self.s.use_planner.assert_not_called()
        self.current.assert_not_called()


if __name__ == "__main__":
    unittest.main()
