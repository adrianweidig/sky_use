"""Verify overlay positioning and lifetime using only in-memory surfaces."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import companion_overlay as overlay, live_control


FIRST, SECOND = "101.11", "202.22"
BOUNDS = [10, 30, 1200, 800]
MOVED = [-1600, -300, 1300, 900]
GUIDE = ((200, 240), ("highlight", (130, 120), (260, 310)), "Sample")


class OverlayFollow(unittest.TestCase):
    def setUp(self):
        self.opts = SimpleNamespace(window=FIRST, whole_window=True, lang="en", apply=True)
        self.layers = []
        self.create = self.enterContext(patch.object(overlay, "_layer", side_effect=self.layer))
        self.enterContext(patch.object(overlay, "sys", SimpleNamespace(platform="win32")))
        self.enterContext(patch.object(overlay, "monotonic", return_value=2.0))

    def layer(self, target):
        layer = Mock(dpi=144 if target == 202 else 96)
        layer.ui.visible.return_value = True
        layer.ui.minimized.return_value = False
        self.layers.append(layer)
        return layer

    def open(self):
        hud = overlay.Overlay(self.opts)
        self.addCleanup(hud.close)
        return hud

    def test_confirmed_switch_uses_new_monitor_dpi_and_rebuilds_optional_guides_only_on_demand(self):
        hud = self.open()
        hud.update(BOUNDS, "found", False, *GUIDE)
        row = dict(window=SECOND, bounds=MOVED, active=True, app="Fixture")
        live = SimpleNamespace(opts=self.opts, desktop=Mock(), token="test", check=Mock(),
                               history=[], clear_guide=Mock(), bind=Mock())
        live.desktop.invoke.side_effect = [dict(windows=[row]), dict(row, foreground=True)]
        live_control._follow(live, row)
        live.clear_guide.assert_called_once_with()
        hud.update(MOVED, "found", False)
        self.assertEqual(self.create.call_args_list, [call(101)] * 4 + [call(202)] * 2)
        for layer in self.layers[:4]:
            layer.close.assert_called_once_with()
        badge, mark = self.layers[4:]
        self.assertEqual(badge.draw.call_args.args[:2], (-738, 507))
        self.assertEqual(badge.draw.call_args.args[2].size, (420, 75))
        mark.draw.assert_not_called()
        hud.update(MOVED, "found", False, *GUIDE)
        self.assertEqual(self.create.call_args_list[-2:], [call(202), call(202)])
        ink, card = self.layers[6:]
        self.assertEqual(mark.draw.call_args.args[:2], (-1460, -120))
        self.assertEqual(mark.draw.call_args.args[2].size, (120, 120))
        self.assertEqual(ink.draw.call_args.args[:2], (-1470, -180))
        self.assertEqual(card.draw.call_args.args[0], -858)
        self.assertEqual(card.draw.call_args.args[2].width, 540)
        hud.close()
        for layer in self.layers:
            layer.close.assert_called_once_with()

    def test_reused_handle_and_equal_geometry_still_redraw_once_for_new_process(self):
        hud = self.open()
        for window in (FIRST, "101.33"):
            self.opts.window = window
            hud.update(BOUNDS, "guided", False, *GUIDE)
            hud.update(BOUNDS, "guided", False, *GUIDE)
        self.assertEqual(self.create.call_args_list, [call(101)] * 8)
        for layer in self.layers:
            layer.draw.assert_called_once()
        for layer in self.layers[4:]:
            layer.close.assert_not_called()

    def test_screen_badge_and_capture_exclusion_stay_on_original_display(self):
        for scope in ("monitor", "desktop"):
            with self.subTest(scope=scope):
                self.create.reset_mock()
                self.opts.screen = scope + "-0123456789abcdef"
                self.opts.indicator_bounds = BOUNDS
                self.opts.window = None
                hud = self.open()
                hud.update(BOUNDS, "ready", False)
                self.assertTrue(hud.visible())
                self.opts.window = SECOND
                hud.update(BOUNDS, "ready", False, *GUIDE)
                self.assertEqual(self.create.call_args_list, [call(tuple(BOUNDS))] * 4)
                self.assertTrue(hud.visible())
                for layer in self.layers[-4:]:
                    layer.close.assert_not_called()
                hud.close()
                self.assertFalse(hud.visible())

    def test_partial_rebind_closes_old_and_new_layers_without_reusing_old_guides(self):
        hud = self.open()
        hud.update(BOUNDS, "found", False, *GUIDE)
        self.opts.window = SECOND
        partial = Mock(dpi=144)
        self.create.side_effect = [partial, RuntimeError("fixture")]
        with self.assertRaisesRegex(RuntimeError, "fixture"):
            hud.update(MOVED, "found", False, *GUIDE)
        partial.draw.assert_not_called()
        partial.close.assert_called_once_with()
        for layer in self.layers:
            layer.close.assert_called_once_with()
        self.create.side_effect = self.layer
        hud.update(MOVED, "found", False, *GUIDE)
        self.assertEqual(self.create.call_args_list[-4:], [call(202)] * 4)
        for layer in self.layers[-4:]:
            layer.draw.assert_called_once()


if __name__ == "__main__":
    unittest.main()
