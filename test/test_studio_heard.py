"""Check Studio's last transcript with fake widgets and no display or speech input."""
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

from skydive_pipeline import studio_heard as ui, studio_i18n


class HeardRowTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        self.frame = self.enterContext(patch.object(tk.Frame, "__init__", return_value=None))
        self.enterContext(patch.object(tk.Frame, "destroy"))
        self.enterContext(patch.object(ui.HeardRow, "pack_propagate"))
        for owner, name in ((tk, "Frame"), (tk, "StringVar"), (ui.ttk, "Style"), (ui.ttk, "Scrollbar")):
            self.enterContext(patch.object(owner, name))
        self.enterContext(patch.object(ui, "Button", side_effect=lambda *a, **kw: Mock(invoke=a[3])))
        self.theme, self.clear = Mock(), Mock()
        self.theme.f.return_value.measure.side_effect = len
        studio = SimpleNamespace(t=self.theme, d=lambda n: round(1.5 * n))
        self.row = ui.HeardRow({"bg": ui.FIELD}, studio, self.clear)
        self.display = self.theme.entry.call_args.args[1]

    def test_selectable_read_only_full_line_and_scroll(self):
        row = self.row
        self.assertEqual(self.frame.call_args.kwargs["height"], 57)
        self.assertEqual(self.theme.entry.call_args.kwargs["state"], "readonly")
        self.assertFalse(self.theme.entry.call_args.kwargs["exportselection"])
        self.display.set.assert_called_with("")
        row.hint.configure.assert_called_with(text="No speech recognized yet")
        long_text = "A long phrase " * 120 + "明天"
        row.update_text("Line one\r\n" + long_text)
        self.display.set.assert_called_with("Line one " + long_text)
        row.entry.focus_set.assert_not_called()
        row.scroll.winfo_manager.return_value = ""
        row._scroll("0", ".25")
        row.scroll.pack.assert_called_once_with(side="bottom", fill="x", before=row.entry)
        row._scroll("0", "1")
        row.scroll.pack_forget.assert_called_once()

    def test_hide_removes_selection_and_never_exposes_incoming_text(self):
        row = self.row
        row.update_text("First")
        row.entry.selection_clear.reset_mock()
        row.toggle_button.invoke()
        row.entry.selection_clear.assert_called_once()
        self.assertEqual(row.toggle_button.text, "Show")
        self.display.set.reset_mock()
        row.update_text("Second")
        self.display.set.assert_called_once_with("")
        row.toggle_button.invoke()
        self.display.set.assert_called_with("Second")
        self.clear.assert_not_called()

    def test_clear_while_hidden_and_destroy_drop_the_latest_line(self):
        row = self.row
        row.toggle()
        row.update_text("A")
        row.clear_button.invoke()
        row.toggle()
        self.display.set.assert_called_with("")
        row.clear_button.set_enabled.assert_called_with(False)
        row.update_text("B")
        row.destroy()
        self.display.set.assert_called_with("")
        self.assertEqual(row._latest, "")
        self.clear.assert_called_once_with()

    def test_monitor_visibility_resets_between_sessions_and_explicit_show_reveals_only_this_turn(self):
        row = self.row
        row.update_text("Previous")
        row.begin(screen=True)
        row.receive({"event": "heard", "text": "Test"})
        self.display.set.assert_called_with("")
        self.assertIn("hidden", ui.disclosure(screen=True))
        row.toggle()
        self.display.set.assert_called_with("Test")
        row.begin()
        self.display.set.assert_called_with("")
        self.assertFalse(row.hidden)


if __name__ == "__main__":
    unittest.main()
