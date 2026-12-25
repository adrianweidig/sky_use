"""Exercise the actual Studio button bindings without a window or physical input."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from skydive_pipeline import studio_theme as theme
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc


class CanvasButton(theme.Button):
    """Keep Tk's drawing calls and event loop entirely in memory."""
    def __init__(self, *args, **kwargs):
        self._w, self.tk = ".test", Mock()
        self.events = {}
        self.bind = self.events.__setitem__
        self.focus_set, self.configure, self.draw = Mock(), Mock(), Mock()
        self.delete, self.create_text, self.create_image = Mock(), Mock(), Mock()
        self.create_rectangle, self.create_line = Mock(), Mock()
        with patch.object(theme.tk.Canvas, "__init__", return_value=None) as init:
            super().__init__(*args, **kwargs)
        self.options = init.call_args.kwargs

    def winfo_width(self):
        return self.options["width"]

    def winfo_height(self):
        return self.options["height"]

    def __getitem__(self, key):
        return self.options[key]

    def fire(self, name, x=1, y=1, widget=None):
        event = SimpleNamespace(widget=self if widget is None else widget, x=x, y=y)
        return self.events[f"<{name}>"](event)


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.t = theme.Theme.__new__(theme.Theme)
        self.t.scale, self.t._check_icons = 1, {}
        self.t.f = lambda *_: SimpleNamespace(measure=lambda text: self.t.d(8 * len(text)))
        self.parent = {"bg": theme.CARD}
        self.command = Mock()
        self.b = CanvasButton(self.parent, self.t, "Choice", self.command, kind="check", height=23)

    def test_press_and_release_without_enter_even_after_repaint(self):
        for kind in ("check", "primary"):
            b = CanvasButton(self.parent, self.t, "Choice", self.command, kind=kind)
            self.assertFalse(b.hover)
            self.assertEqual(b.fire("Button-1"), "break")
            b.focus_set.assert_called_once_with()
            b.fire("Configure")
            b.hover = False
            self.assertEqual(b.fire("ButtonRelease-1", b.winfo_width()-1, b.winfo_height()-1), "break")
            b.fire("ButtonRelease-1")
            self.command.assert_called_once_with()
            self.command.reset_mock()

    def test_release_alone_or_outside_either_edge_never_invokes(self):
        b = self.b
        b.fire("Enter")
        b.fire("ButtonRelease-1")
        for coords in ((-1, 0), (0, -1), (b.winfo_width(), 0), (0, b.winfo_height()), (1, 1, object())):
            b.fire("Button-1", *coords)
            b.fire("Enter")
            b.fire("ButtonRelease-1")
            b.fire("Button-1")
            b.fire("ButtonRelease-1", *coords)
            b.fire("ButtonRelease-1")
        self.command.assert_not_called()

    def test_cancelled_press_cannot_fire_after_reentry(self):
        b = self.b
        for event in ("Leave", "B1-Motion", "Unmap", "FocusOut", "Escape"):
            b.fire("Button-1")
            self.assertNotEqual(b.fire(event, -1), "break")
            b.fire("Enter")
            b.fire("ButtonRelease-1")
        b.fire("Button-1")
        b.set_enabled(False)
        b.set_enabled(True)
        b.fire("ButtonRelease-1")
        self.command.assert_not_called()

    def test_keyboard_and_disabled_controls(self):
        b = self.b
        for key in ("space", "Return", "KP_Enter"):
            b.fire("Button-1")
            self.assertEqual(b.fire(key), "break")
            b.fire("ButtonRelease-1")
        self.assertEqual(self.command.call_count, 3)
        b.set_enabled(False)
        self.assertFalse(b.configure.call_args.kwargs["takefocus"])
        for key in ("Enter", "Button-1", "ButtonRelease-1", "space", "Return", "KP_Enter"):
            b.fire(key)
        self.assertEqual(self.command.call_count, 3)
        self.assertFalse(b.hover)

    def test_toggle_tracks_external_writes_and_detaches_on_destroy(self):
        value = Mock()
        value.get.return_value = False
        value.trace_add.return_value = "trace"
        with patch.object(theme, "Button", CanvasButton):
            control = self.t.check(self.parent, "Choice", value)
        control.fire("space")
        value.set.assert_called_once_with(True)
        value.get.return_value = True
        value.trace_add.call_args.args[1]()
        self.assertTrue(control.active)
        control.draw.assert_called_once_with()
        control.fire("Destroy")
        value.trace_remove.assert_called_once_with("write", "trace")

    def test_label_fits_and_focus_survives_without_pillow(self):
        with patch.dict(sys.modules, {"PIL": None}):
            for self.t.scale in (1, 1.25, 1.5, 2):
                b = CanvasButton(self.parent, self.t, "A long choice", self.command, kind="check",
                                 width=12, height=23, active=True)
                b.tk.call.return_value = b._w
                theme.Button.draw(b)
                left, _ = b.create_text.call_args.args
                self.assertEqual(left, self.t.d(28))
                self.assertGreater(b.winfo_width(), left + b.face.measure(b.text))
                self.assertEqual(b.create_rectangle.call_count, 2)
                b.create_line.assert_called_once()
                b.create_image.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow unavailable")
    def test_check_pixels_and_per_theme_cache_at_each_scale(self):
        from PIL import ImageColor

        with patch("PIL.ImageTk.PhotoImage", return_value=object()) as photo:
            for self.t.scale in (1, 1.25, 1.5, 2):
                self.b.active = True
                height = self.t.d(23)
                theme._draw_check(self.b, height, True)
                theme._draw_check(self.b, height, True)
                icon = photo.call_args.args[0]
                edge = self.t.d(16) + 2 * self.t.d(3)
                self.assertEqual((icon.mode, icon.size), ("RGB", (edge, edge)))
                self.assertEqual(icon.getpixel((0, 0)), ImageColor.getrgb(theme.CARD))
                self.assertEqual(icon.getpixel((edge // 2, 0)), ImageColor.getrgb(theme.PINK))
                self.assertIn(ImageColor.getrgb(theme.DARK), {rgb for _, rgb in icon.getcolors(4096)})
            self.assertEqual(photo.call_count, 4)
            self.assertEqual(self.b.create_image.call_count, 8)


if __name__ == "__main__":
    unittest.main()
