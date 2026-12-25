"""Microphone menu with synthetic metadata. Never enumerate devices or start recording."""
import json
import os
from pathlib import Path
import queue
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter as tk
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

from skydive_pipeline import studio_i18n, studio_input_menu as ui
from skydive_pipeline.studio_input_menu import _Field
from skydive_pipeline.studio_theme import FIELD, LINE, PINK, Theme


FIRST, SECOND = (0, "a" * 64), (64321, "b" * 64)


def device(identity, name="Desk microphone", host="DriverSentinel"):
    return dict(index=identity[0], key=identity[1], name=name, host=host)


def job():
    return SimpleNamespace(events=queue.SimpleQueue(), stop=Mock())


def reply(process, *inputs):
    data = json.dumps(dict(voices=[], inputs=inputs))
    process.events.put(("out", data[:20]))
    process.events.put(("err", "DiagnosticSentinel"))
    process.events.put(("out", data[20:]))
    process.events.put(("done", 0))


class InputMenuTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        self.field = self.enterContext(patch.object(ui, "_Field")).return_value
        self.field.enabled = True
        self.field.set_enabled.side_effect = lambda value: setattr(self.field, "enabled", value)
        self.field.winfo_height.return_value = 34
        self.field.winfo_width.return_value = 270
        self.field.winfo_rooty.return_value = 580
        root = self.field.winfo_toplevel.return_value
        root.winfo_rooty.return_value = 0
        root.winfo_height.return_value = 680
        root.grab_current.return_value = None
        self.popup = self.enterContext(patch.object(ui.tk, "Frame")).return_value
        self.tree = self.enterContext(patch.object(ui.ttk, "Treeview")).return_value
        self.scroll = self.enterContext(patch.object(ui.ttk, "Scrollbar")).return_value
        self.rows, self.current = {}, ""
        self.tree.get_children.side_effect = lambda: tuple(self.rows)
        self.tree.delete.side_effect = lambda *_: self.rows.clear()
        self.tree.insert.side_effect = self.insert
        self.tree.focus.side_effect = self.focus
        self.tree.winfo_width.return_value = 270
        self.tree.identify_row.side_effect = lambda y: str(y)
        self.face = SimpleNamespace(measure=lambda text: 7 * len(text))
        theme = SimpleNamespace(d=round, f=lambda _: self.face)
        self.s = SimpleNamespace(t=theme, job=None, closing=False, platform="linux",
                                 runner=Mock(side_effect=lambda _: job()))
        self.live = SimpleNamespace(s=self.s, device=None, device_key="", device_name="", voice_changed=Mock())
        self.menu = ui.InputMenu(None, self.live)
        self.addCleanup(self.menu.close)

    def insert(self, parent, position, *, values, tags):
        item = str(len(self.rows))
        self.rows[item] = values[0]
        return item

    def focus(self, item=None):
        if item is not None:
            self.current = item
        return self.current

    def finish(self, *devices):
        reply(self.menu.job, *devices)
        self.menu._poll()

    def choose(self, label):
        self.focus(next(key for key, name in self.rows.items() if name == label))
        self.menu._choose()

    def test_only_user_interaction_queries_metadata_and_sync_never_opens_a_microphone(self):
        self.menu.sync()
        self.assertEqual(self.field.text, "Default microphone")
        self.live.device, self.live.device_key = FIRST
        self.live.device_name = "Example"
        self.menu.sync()
        self.assertEqual(self.field.text, "Example")
        self.menu.set_enabled(False)
        self.menu._open()
        self.menu.set_enabled(True)
        self.s.runner.assert_not_called()
        self.menu._open()
        self.menu._open()
        self.s.runner.assert_called_once_with(["voice", "--list"])
        self.assertIn("Finding microphones…", self.rows.values())
        self.finish(device(FIRST, "Example"))
        self.assertEqual(self.rows[self.current], "Example")
        self.live.voice_changed.assert_not_called()

    def test_same_name_devices_keep_distinct_bindings_and_standard_is_an_explicit_choice(self):
        self.menu._open()
        self.finish(device(FIRST), device(SECOND, host="OtherSentinel"))
        self.assertEqual(list(self.rows.values()), ["Default microphone", "Desk microphone (1)",
                                                    "Desk microphone (2)", "Refresh"])
        self.assertNotIn(str(SECOND[0]), str(self.rows))
        self.assertNotIn(SECOND[1], str(self.rows))
        self.choose("Desk microphone (2)")
        self.assertEqual((self.live.device, self.live.device_key), SECOND)
        self.assertEqual(self.live.device_name, "Desk microphone (2)")
        self.assertEqual(self.field.text, "Desk microphone (2)")
        self.live.voice_changed.assert_called_once_with()
        self.menu._open()
        process = self.menu.job
        self.choose("Default microphone")
        process.stop.assert_called_once_with()
        self.assertEqual((self.live.device, self.live.device_key, self.live.device_name), (None, "", ""))
        self.assertEqual(self.live.voice_changed.call_count, 2)

    def test_refresh_never_substitutes_a_reused_index_or_an_invalid_device_key(self):
        self.menu._open()
        self.finish(device(FIRST))
        self.choose("Desk microphone")
        self.menu._open()
        self.finish(device((0, "c" * 64)), device((1, "invalid"), "Bad"),
                    device(SECOND, "Duplicate"), device(SECOND, "Duplicate"))
        self.assertTrue(self.field.warning)
        self.assertEqual(self.field.text, "Unavailable · Desk microphone")
        self.assertEqual(list(self.rows.values()), ["Default microphone", "Desk microphone", "Refresh"])
        self.assertEqual((self.live.device, self.live.device_key), FIRST)
        self.live.voice_changed.assert_called_once_with()
        self.choose("Refresh")
        self.finish(device(FIRST))
        self.assertFalse(self.field.warning)
        self.assertEqual(self.rows[self.current], "Desk microphone")
        self.assertEqual(self.s.runner.call_args_list, [call(["voice", "--list"])] * 3)
        self.live.voice_changed.assert_called_once_with()

    def test_escape_disabling_and_destroy_cancel_only_the_pending_query(self):
        for cancel in (self.menu._escape, self.menu.close, lambda: self.menu.set_enabled(False), self.menu._destroy):
            self.menu.set_enabled(True)
            self.menu._open()
            process = self.menu.job
            cancel()
            reply(process, device(FIRST))
            self.menu._poll()
            process.stop.assert_called_once_with()
            self.assertIsNone(self.menu.popup)
            self.assertIsNone(self.menu.timer)
        self.assertEqual(self.field.after_cancel.call_count, 4)
        self.menu._open()
        self.assertIsNone(self.menu.job)
        self.live.voice_changed.assert_not_called()

    def test_lost_focus_or_new_studio_task_prevents_pending_selection(self):
        self.menu._open()
        self.finish(device(FIRST))
        self.s.job = Mock()
        self.choose("Desk microphone")
        self.s.job.stop.assert_not_called()
        self.assertIsNone(self.menu.popup)
        self.live.voice_changed.assert_not_called()
        self.menu._open()
        self.assertIsNone(self.menu.job)

    def test_empty_invalid_or_stalled_query_can_be_retried_without_echoing_diagnostics(self):
        self.menu._open()
        self.finish()
        self.assertIn("No microphones found", self.rows.values())
        self.choose("Refresh")
        self.menu.job.events.put(("out", "DiagnosticSentinel"))
        self.menu.job.events.put(("done", 0))
        self.menu._poll()
        self.assertIn("Search failed", self.rows.values())
        self.choose("Refresh")
        process = self.menu.job
        self.menu.deadline = 0
        self.menu._poll()
        process.stop.assert_called_once_with()
        self.s.runner.side_effect = OSError("PrivatePathSentinel")
        self.choose("Refresh")
        self.assertNotIn("Sentinel", str(self.rows))
        self.assertIsNone(self.menu.job)
        self.live.voice_changed.assert_not_called()

    def test_release_on_different_row_or_outside_never_chooses_a_device(self):
        self.menu._open()
        self.finish(*(device((i, "d" * 64), f"Mic {i}") for i in range(12)))
        self.assertEqual(self.popup.place.call_args.kwargs["anchor"], "sw")
        self.scroll.pack.assert_called_once()
        start = SimpleNamespace(x=35, y=1)
        for end in (SimpleNamespace(x=35, y=2), SimpleNamespace(x=-1, y=1), start):
            if end is not start:
                self.menu._press(start)
            self.menu._release(end)
        self.live.voice_changed.assert_not_called()
        self.menu._press(start)
        self.menu._release(start)
        self.assertEqual(self.live.device, 0)
        self.live.voice_changed.assert_called_once_with()

    def test_long_names_keep_their_distinguishing_suffix_clear_of_the_arrow(self):
        name = "Long " * 18 + "microphone"
        data = dict(voices=[], inputs=[device(SECOND, name), device(FIRST, name)])
        names = ui._labels(data)
        self.field.t, self.field.face = self.s.t, self.face
        self.s.t.choice_arrows = {PINK: "highlighted"}
        self.field.hover = True
        self.field.text = names[SECOND]
        for width in (270, 450):
            self.field.winfo_width.return_value = width
            _Field.draw(self.field)
            short = self.field.create_text.call_args.kwargs["text"]
            self.assertLessEqual(self.face.measure(short), width - 44)
            self.assertTrue(short.endswith("(2)"))
            self.assertNotIn("Driver", short)
            arrow = self.field.create_image.call_args
            self.assertEqual(arrow.kwargs, {"anchor": "e", "image": "highlighted"})
            self.assertLess(self.face.measure(short) + 10, arrow.args[0] - 32)
            self.assertLess(arrow.args[0], width)
        names = ui._labels(dict(voices=[], inputs=[device(FIRST, "Refresh"), device(SECOND, "Refresh (1)")]))
        self.assertEqual(len(set(names.values()) | {"Refresh"}), 3)


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Requires the isolated Studio Xvfb display")
class IsolatedInputWindow(unittest.TestCase):
    def test_flat_field_keyboard_mouse_and_escape(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("960x700+0+0")
        theme = Theme(root)
        s = SimpleNamespace(t=theme, platform="linux", job=None, closing=False, runner=Mock(side_effect=lambda _: job()))
        live = SimpleNamespace(s=s, device=None, device_key="", device_name="", voice_changed=Mock())
        menu = ui.InputMenu(root, live)
        field = menu.widget
        field.place(x=20, y=40, width=theme.d(270))
        field.focus_force()
        root.update()
        self.assertEqual(field.winfo_height(), theme.d(34))
        self.assertEqual((field["bg"], field["highlightbackground"], field["highlightcolor"]), (FIELD, LINE, PINK))
        arrows = [field.bbox(i) for i in field.find_all() if field.type(i) == "image"]
        self.assertEqual(len(arrows), 1)
        self.assertLess(arrows[0][2], field.winfo_width())
        s.runner.assert_not_called()
        field.event_generate("<Down>")
        root.update()
        field.after_cancel(menu.timer)
        reply(menu.job, device(FIRST))
        menu._poll()
        root.update()
        self.assertIs(root.focus_get(), menu.tree)
        self.assertEqual(menu.popup.winfo_width(), field.winfo_width())
        menu.tree.event_generate("<Down>")
        menu.tree.event_generate("<Return>")
        root.update()
        self.assertEqual((live.device, live.device_key), FIRST)
        self.assertIsNone(root.grab_current())
        field.place_configure(width=theme.d(450))
        root.update()
        field.event_generate("<ButtonPress-1>", x=10, y=8)
        field.event_generate("<ButtonRelease-1>", x=10, y=8)
        root.update()
        process = menu.job
        menu.tree.event_generate("<Escape>")
        root.update()
        process.stop.assert_called_once_with()
        self.assertIsNone(root.grab_current())
        self.assertIsNone(menu.popup)
        live.voice_changed.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
