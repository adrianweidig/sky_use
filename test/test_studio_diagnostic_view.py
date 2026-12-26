"""Use only synthetic diagnostics and an isolated display."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_studio as studio


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "GUI tests require an isolated Xvfb display")
class DiagnosticViewTests(unittest.TestCase):
    def test_details_without_system_check_can_manage_local_diagnostics(self):
        self.addCleanup(studio.set_language, studio.language())
        studio.set_language("en")
        root = studio.tk.Tk()
        self.addCleanup(root.destroy)
        app = studio.Studio.__new__(studio.Studio)
        app.root, app.job, app.installation_checked = root, None, False
        app.t = studio.Theme(root)
        app.d, app.log = app.t.d, "synthetic technical output"
        data = Mock()
        data.enabled.return_value = True
        data.report.return_value = ""
        self.enterContext(patch("skydive_pipeline.live_diagnostics", data, create=True))
        confirm = self.enterContext(patch.object(studio.messagebox, "askyesno", return_value=False))

        def find(parent, kind, label=None):
            root.update_idletasks()
            widget, = [child for child in parent.winfo_children() if isinstance(child, kind)
                       and (label is None or child.text == label)]
            return widget

        app.show_log()
        details = find(root, studio.tk.Toplevel)
        find(find(details, studio.tk.Frame), studio.Button, "Live diagnostics").invoke()
        dialog = find(details, studio.tk.Toplevel)
        actions, body = [child for child in dialog.winfo_children() if isinstance(child, studio.tk.Frame)]
        box = find(body, studio.tk.Text)
        clear = find(actions, studio.Button, "Clear")
        self.assertFalse(clear.enabled)
        self.assertEqual(box.get("1.0", "end-1c"), "No Live diagnostics saved.")
        data.report.return_value = "13:25:17  recognition  timeout"
        find(actions, studio.Button, "Refresh").invoke()
        self.assertEqual(box.get("1.0", "end-1c"), data.report.return_value)
        self.assertEqual(str(box["state"]), "disabled")
        # A later successful activation must not inherit an older error.
        cause = data.report.call_args.kwargs["explain"]
        rows = [[0, "mic_enabled"], [5, "wake_missed"], [12, "acoustic_match"], [25, "output_failed"]]
        self.assertIn("Check the voice", cause(rows))
        self.assertIsNone(cause(rows + [[50, "output_ok"]]))
        self.assertIn("discarded", cause(rows + [[80, "input_short_block"], [81, "dictation_microphone"]]))
        self.assertIn("full access", cause([[0, "recognized"], [10, "needs_input", "full_access_required"]]))
        self.assertIsNone(cause([[0, "process_exit", "missing_result", "studio_stop"]]))
        data.report.return_value = "2026-01-01 01:23:45   SkyUse 4.7.2\n→ " + cause(rows)
        find(actions, studio.Button, "Refresh").invoke()
        self.assertTrue(box.tag_ranges("heading"))
        self.assertTrue(box.tag_ranges("advice"))
        save = find(dialog, studio.Button, "Save diagnostics locally")
        data.enabled.return_value = False
        save.invoke()
        data.set_enabled.assert_called_once_with(False)
        self.assertFalse(save.active)
        clear.invoke()
        data.clear.assert_not_called()
        confirm.return_value = True
        data.report.return_value = ""
        clear.invoke()
        data.clear.assert_called_once_with()
        self.assertFalse(clear.enabled)
        find(actions, studio.Button, "Close").invoke()
        self.assertIs(root.grab_current(), details)
        self.assertEqual(find(details, studio.tk.Text).get("1.0", "end-1c"), app.log)
