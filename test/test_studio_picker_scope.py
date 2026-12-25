"""Use synthetic dimensions only. No desktop enumeration, capture, input or Tk root."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

from skydive_pipeline import studio_i18n as i18n, studio_picker as picker

WINDOW = dict(window="11.22", app="Example", bounds=[120, 45, 3840, 2160])
MONITOR = dict(window="monitor-1234567890abcdef", kind="monitor", app="Monitor 2",
               bounds=[-3840, -180, 3840, 2160])
DESKTOP = dict(window="desktop-1234567890abcdef", kind="desktop", app="Desktop",
               bounds=[-3840, -180, 7680, 2340])


class Variable:
    def __init__(self, _):
        self.value = ""

    def trace_add(self, _, callback):
        self.changed = callback

    def set(self, value):
        self.value = value
        self.changed()

    def get(self):
        return self.value


def button(_, theme, text, command, **options):
    b = Mock(enabled=True, text=text, kind=options.get("kind", ""))
    b.face.measure.side_effect = len
    b.set_enabled.side_effect = lambda value: setattr(b, "enabled", value)
    b.invoke.side_effect = lambda: command() if b.enabled else None
    return b


class PickerScopeTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("en")
        self.callback, self.tree, self.theme = Mock(), Mock(), Mock()
        self.tree.selection.return_value = ()
        self.tree.selection_set.side_effect = lambda i: setattr(self.tree.selection, "return_value", (i,))
        self.theme.d.side_effect = int
        self.theme.entry.side_effect = lambda *a, **kw: Mock()
        self.enterContext(patch.object(picker, "modal"))
        self.enterContext(patch.object(picker, "center"))
        self.enterContext(patch.object(picker, "Button", side_effect=button))
        self.table = self.enterContext(patch.object(picker, "table", return_value=(Mock(), self.tree)))
        self.enterContext(patch.object(picker.tk, "Frame"))
        self.enterContext(patch.object(picker.tk, "StringVar", Variable))
        canvas = self.enterContext(patch.object(picker.tk, "Canvas")).return_value
        canvas.winfo_width.return_value, canvas.winfo_height.return_value = 550, 162

    def open(self, rows, selected=None, region=(), **kw):
        self.tree.selection.return_value = ()
        self.p = picker.Picker(Mock(), self.theme, rows, selected, region, self.callback, **kw)
        if self.tree.selection():
            self.p.select()
        return self.p

    def select(self, index):
        self.tree.selection_set(str(index))
        self.p.select()

    def test_default_is_crop_only_including_four_million_pixel_limit(self):
        p = self.open([MONITOR, WINDOW, DESKTOP], WINDOW["window"])
        self.assertEqual(p.windows, [WINDOW])
        self.assertIsNone(p.whole_button)
        p.use_whole()
        for region in ((0, 0, 3840, 2160), (0, 0, 2001, 2000), (0, 0, 7, 8)):
            p.set_region(region)
            self.assertFalse(p.use_button.enabled)
            p.use()
        self.callback.assert_not_called()
        p.set_region((10, 10, 2000, 2000))
        p.use_button.invoke()
        self.callback.assert_called_once_with(WINDOW, (3840, 2160), (10, 10, 2000, 2000))

    def test_whole_window_is_an_explicit_action_separate_from_a_crop(self):
        p = self.open([WINDOW], allow_whole=True)
        self.assertFalse(p.whole_button.enabled)
        self.select(0)
        self.assertTrue(p.use_button.enabled and p.whole_button.enabled)
        p.set_region((0, 0, 2100, 2000))
        self.assertFalse(p.use_button.enabled)
        self.callback.assert_not_called()
        p.whole_button.invoke()
        self.callback.assert_called_once_with(WINDOW, (3840, 2160), (0, 0, 3840, 2160))

    def test_restored_full_window_can_be_cropped_with_the_diagram(self):
        p = self.open([WINDOW], WINDOW["window"], (0, 0, 3840, 2160), allow_whole=True)
        self.assertFalse(p.use_button.enabled)
        p.use()
        p.whole_button.focus_set.assert_called_once()
        self.callback.assert_not_called()
        x, y = p.origin
        p.press(SimpleNamespace(x=x, y=y))
        p.drag(SimpleNamespace(x=x + 640 * p.step, y=y + 320 * p.step))
        self.assertTrue(p.use_button.enabled)
        p.use()
        self.callback.assert_called_once_with(WINDOW, (3840, 2160), (0, 0, 640, 320))

    def test_screen_rows_use_the_entire_relative_surface_only(self):
        for source, label in ((MONITOR, "Entire monitor"), (DESKTOP, "Entire desktop")):
            with self.subTest(kind=source["kind"]):
                p = self.open([source], source["window"], (1, 2, 20, 20), allow_whole=True)
                self.assertNotIn(source["window"], repr(self.table.call_args.args[3]))
                self.assertEqual(p.whole_button.text, label)
                self.assertFalse(p.use_button.enabled or p.reset_button.enabled)
                for entry in p.entries:
                    self.assertEqual(entry.configure.call_args.kwargs["state"], "disabled")
                p.press(SimpleNamespace(x=20, y=20))
                p.drag(SimpleNamespace(x=30, y=35))
                p.reset()
                p.set_region((1, 2, 20, 20))
                p.use()
                self.callback.assert_not_called()
                size = tuple(source["bounds"][2:])
                self.assertEqual(p.region, (0, 0, *size))
                p.whole_button.invoke()
                self.callback.assert_called_once_with(source, size, (0, 0, *size))
                self.callback.reset_mock()

    def test_changing_selection_does_not_confirm_a_stale_source(self):
        p = self.open([MONITOR, WINDOW], MONITOR["window"], allow_whole=True)
        self.tree.selection_set("1")
        p.whole_button.invoke()
        self.callback.assert_not_called()
        p.select()
        self.assertTrue(p.use_button.enabled and p.reset_button.enabled)
        for entry in p.entries:
            self.assertEqual(entry.configure.call_args.kwargs["state"], "normal")
        self.tree.selection.return_value = ()
        p.select()
        self.assertFalse(p.whole_button.enabled or p.use_button.enabled)
        self.callback.assert_not_called()

    def test_whole_scope_limits_do_not_relax_crop_limits_or_exclude_a_valid_crop(self):
        sizes = [(8, 8), (32768, 2048), (32768, 2049), (32769, 512), (7, 600)]
        p = self.open([dict(WINDOW, bounds=[0, 0, *size]) for size in sizes], allow_whole=True)
        for index, (whole, crop) in enumerate(((True, False), (True, True), (False, True),
                                               (False, True), (False, False))):
            with self.subTest(size=sizes[index]):
                self.select(index)
                self.assertEqual((p.whole_button.enabled, p.use_button.enabled), (whole, crop))
        self.callback.assert_not_called()

    def test_invalid_screen_extent_or_mismatched_kind_cannot_be_used_as_a_window(self):
        too_big = dict(DESKTOP, bounds=[0, 0, 32768, 3000])
        p = self.open([dict(MONITOR, kind="desktop"), dict(MONITOR, kind=None), too_big],
                      DESKTOP["window"], allow_whole=True)
        self.assertEqual(p.windows, [too_big])
        p.reset()
        p.set_region((0, 0, 320, 160))
        p.use()
        p.use_whole()
        self.assertFalse(p.whole_button.enabled or p.use_button.enabled)
        self.callback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
