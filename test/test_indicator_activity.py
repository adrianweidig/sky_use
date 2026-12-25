"""Windows indicator rendering and lifecycle with no user32, desktop or input calls."""
from __future__ import annotations

import ctypes
import importlib.util
import os
import sys
import threading
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image, ImageChops, ImageFont

SCRIPTS = Path(__file__).absolute().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from skydive_pipeline import indicator_activity as policy
from skydive_pipeline import pointer


class Library:
    def __init__(self, *_args, **_kwargs):
        pass

    def __getattr__(self, key):
        result = Mock(return_value=1)
        setattr(self, key, result)
        return result


def display_module():
    spec = importlib.util.spec_from_file_location("simulated_indicator", SCRIPTS / "indicator.py")
    module = importlib.util.module_from_spec(spec)
    with patch.object(ctypes, "WinDLL", Library, create=True), patch.dict(os.environ, WINDIR=os.getenv("WINDIR", "")):
        spec.loader.exec_module(module)
    # Pillow's built-in font also lets the rendering checks run on Linux.
    if not (module.FONT / "seguisb.ttf").is_file():
        module.font = lambda _, size: ImageFont.load_default(size=size)
    return module


class Layout(unittest.TestCase):
    def test_windows_mcp_and_legacy_alias_use_the_same_notice_without_opening_a_session(self):
        import skytools

        calls = []

        def fake(name, _args):
            calls.append(name)
            return {"error": "synthetic"} if name == "skyuse_stop" else {}

        indicator = SimpleNamespace(window_notice=Mock())
        with patch.object(sys, "platform", "win32"), patch.dict(sys.modules, {"indicator": indicator}), \
                patch.object(skytools, "invoke", side_effect=fake):
            for name in ("skyuse_windows", "skydive_windows", "skyuse_start", "skyuse_run", "skyuse_stop"):
                skytools.reply({"method": "tools/call", "params": {"name": name, "arguments": {}}})
        self.assertEqual(calls, ["skyuse_windows", "skyuse_windows", "skyuse_start", "skyuse_run", "skyuse_stop"])
        self.assertEqual([item.args[0] for item in indicator.window_notice.call_args_list], [True, True, False])

    @unittest.skipUnless(sys.platform == "win32", "Windows kernel object namespace")
    def test_isolated_kernel_names_are_exclusive_and_drop_when_closed(self):
        # A fresh test-only namespace. The functions used here only touch
        # kernel32 and never enumerate, draw, capture or send input.
        spec = importlib.util.spec_from_file_location("slot_indicator", SCRIPTS / "indicator.py")
        ui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ui)
        ui._NAMES = "Local\\SkyUse.Test." + uuid.uuid4().hex + "."
        ui._ACTIVE = ui._NAMES + "active"
        self.assertFalse(ui._activity_present())
        owner = ui._unique(ui._ACTIVE)
        try:
            self.assertTrue(ui._activity_present())
            self.assertIsNone(ui._unique(ui._ACTIVE))
        finally:
            ui.closeSlot(owner)
        self.assertFalse(ui._activity_present())
        replacement = ui._unique(ui._ACTIVE)
        self.assertTrue(replacement)
        ui.closeSlot(replacement)

    def test_reserved_positions_compact_and_switch_screens(self):
        names = set()

        def reserve(screen, index):
            key = screen, index
            if key not in names:
                names.add(key)
                return key
            return None

        first = policy.Slot(reserve, names.remove)
        other = policy.Slot(reserve, names.remove)
        left = (-3840, 0, 3840, 2160)
        right = (0, 0, 3840, 2160)
        self.assertEqual(first.choose(left, 0), 0)
        self.assertEqual(other.choose(left, 0), 1)
        self.assertEqual(first.choose(right, .1), 0)
        self.assertEqual(other.choose(left, .5), 1)
        self.assertEqual(other.choose(left, 1.1), 0)
        self.assertEqual(len(names), 2)
        first.close()
        other.close()
        self.assertFalse(names)

    def test_physical_coordinates_scale_and_leave_the_cursor_uncovered(self):
        for dpi in (96, 120, 144, 192, 216, 240, 288, 384, 480):
            screen = -3840, -2160, 3840, 2160
            width, height = size = tuple(round(n * dpi / 96) for n in (250, 50))
            places = [policy.placement(screen, size, i) for i in range(3)]
            self.assertEqual(len(set(places)), 3)
            for i, (x, y) in enumerate(places):
                sprite = Image.new("RGBA", (round(68 * dpi / 96),) * 2)
                cursor = (x + width // 2, y + 1, sprite)
                left, top = policy.placement(screen, size, i, cursor)
                self.assertGreaterEqual(left, screen[0])
                self.assertLessEqual(left + width, 0)
                self.assertGreaterEqual(top, y + 1 + sprite.height)
                self.assertLessEqual(top + height, 0)

    def test_static_art_and_cached_animation_are_separate(self):
        ui = display_module()
        for dpi in (96, 144, 192, 480):
            read = ui.render("live", dpi, "observe")
            drive = ui.render("live", dpi, "control")
            static = read.tobytes()
            a = policy.animate(read, 0, True, True)
            b = policy.animate(read, 8, True, True)
            self.assertEqual(read.tobytes(), static)
            self.assertNotEqual(read.tobytes(), drive.tobytes())
            self.assertEqual(a.getpixel((0, 0))[-1], 0)
            bounds = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox()
            self.assertGreaterEqual(bounds[1], round(34 * dpi / 96))
            self.assertLessEqual(bounds[3], round(38 * dpi / 96))
            self.assertLess(ui.ready_badge(dpi).width, read.width)
        self.assertLessEqual(policy._ribbon.cache_info().currsize, 64)

    def test_action_and_idle_activity_have_separate_cadences(self):
        self.assertEqual(policy.activity("type", .5, True, "blue"), ("pink", 5))
        self.assertEqual(policy.activity("live", .5, True, "blue"), ("blue", 3))
        self.assertEqual(policy.activity("background", .5, False, "blue"), ("blue", 2))
        self.assertEqual(policy.activity("preview", .5, True, "blue"), ("blue", 3))
        self.assertEqual(policy.activity("verify", .5, True, "blue", cursor=True), ("pink", 5))


class WindowsLayers(unittest.TestCase):
    def setUp(self):
        self.ui = ui = display_module()
        self.now = 0.
        self.error = 0
        self.names = {}
        self.layers = []
        self.enterContext(patch.object(ctypes, "set_last_error", self.set_error, create=True))
        self.enterContext(patch.object(ctypes, "get_last_error", lambda: self.error, create=True))
        self.enterContext(patch.object(ctypes, "WinError", OSError, create=True))
        self.enterContext(patch.object(pointer, "monotonic", lambda: self.now))
        ui.clock = lambda: self.now
        ui.peek.return_value = ui.minimized.return_value = 0
        ui.fore.return_value = 77
        ui.createSlot.side_effect = self.new_handle
        ui.openSlot.side_effect = self.open_handle
        ui.closeSlot.side_effect = self.close_handle
        ui.geometry = Mock(side_effect=lambda target, sensor, point=None: (
            (-1200, 0, 1200, 800, 144) if point else (0, 0, 1920, 1080, 96)))
        ui.Layer = self.make_layer

    def make_layer(self):
        layer = Mock(hwnd=len(self.layers) + 10)
        self.layers.append(layer)
        return layer

    def set_error(self, code):
        self.error = code

    def new_handle(self, _security, owned, name):
        self.assertFalse(owned)
        self.set_error(183 if name in self.names.values() else 0)
        handle = 1 + max(self.names, default=0)
        self.names[handle] = name
        return handle

    def open_handle(self, _access, inherit, name):
        self.assertFalse(inherit)
        if name in self.names.values():
            return self.new_handle(None, False, name)
        self.set_error(2)
        return None

    def close_handle(self, handle):
        self.names.pop(handle)
        return True

    def test_click_through_visibility_is_checked_and_recovers_or_stops(self):
        ui = display_module()
        layer = ui.Layer()
        style = ui.create.call_args.args[0]
        self.assertEqual(style & 0x080800A8, 0x080800A8)
        self.assertEqual(ui.create.call_args.args[2], "")
        layer.reveal()
        self.assertTrue(ui.position.call_args.args[-1] & 0x10)  # SWP_NOACTIVATE
        ui.visible.return_value = 0
        with self.assertRaises(OSError):
            layer.reveal()
        layer.close()

    def test_standby_has_no_session_input_capture_or_foreground_query(self):
        ui = self.ui
        worker = ui._Standby()
        handle = None
        ticks = 0

        def advance(_):
            nonlocal handle, ticks
            ticks += 1
            if ticks == 2:
                handle = ui.createSlot(None, False, ui._ACTIVE)
            if ticks == 3:
                ui.closeSlot(handle)
            if ticks == 4:
                worker.closed.set()

        worker.closed.wait = advance
        worker.run()
        self.assertEqual(self.layers[0].paint.call_count, 2)
        ui.show.assert_called_once_with(10, 0)
        ui.fore.assert_not_called()
        ui.physical.assert_not_called()
        self.assertTrue(all(call.args[0] is None for call in ui.geometry.call_args_list))
        self.assertFalse(self.names)

    def test_second_standby_takes_over_only_after_the_previous_release(self):
        ui = self.ui
        first = ui._unique(ui._NAMES + "ready")
        next_worker = ui._Standby()
        delays = []

        def advance(timeout):
            delays.append(timeout)
            if len(delays) == 1:
                self.assertFalse(self.layers)
                self.assertEqual(len(self.names), 1)
                ui.closeSlot(first)
            else:
                next_worker.closed.set()

        next_worker.closed.wait = advance
        next_worker.run()
        self.assertEqual(delays, [2, .35])
        self.assertEqual(self.layers[0].paint.call_count, 1)
        self.assertFalse(self.names)

    def test_explicit_helper_slot_is_independent_of_active_renderer(self):
        ui = self.ui
        self.assertFalse(ui.standby_helper())
        badge = ui._unique(ui._NAMES + "ready")
        helper = ui.reserve_standby_helper()
        self.assertTrue(ui.standby_helper())
        self.assertIsNone(ui.reserve_standby_helper())
        ui.closeSlot(badge)
        self.assertFalse(ui.standby_owner())
        self.assertTrue(ui.standby_helper())
        ui.closeSlot(helper)
        self.assertFalse(ui.standby_helper())

    def test_competing_show_process_exits_without_a_window_or_retry(self):
        ui = self.ui
        self.assertFalse(ui.standby_owner())
        first = ui._unique(ui._NAMES + "ready")
        self.assertTrue(ui.standby_owner())
        pending = ui._Standby(takeover=False)
        pending.closed.wait = Mock(side_effect=AssertionError)
        pending.run()
        self.assertTrue(pending.closed.is_set())
        self.assertFalse(self.layers)
        self.assertEqual(len(self.names), 1)
        ui.closeSlot(first)
        self.assertFalse(ui.standby_owner())

    def test_process_hooks_are_explicit_and_coalesce(self):
        ui = self.ui
        ui._Standby.start = Mock()
        ui._WindowNotice.start = Mock()
        ui.standby(False)
        ui.standby("yes")
        ui._Standby.start.assert_not_called()
        ui.standby(True)
        ui.standby(True)
        owner = ui._standby
        ui._Standby.start.assert_called_once()
        ui.window_notice()
        notice = ui._listing
        self.now += .5
        ui.window_notice()
        self.assertEqual(notice.until, self.now + policy.LIST_SECONDS)
        ui._WindowNotice.start.assert_called_once()
        ui.window_notice(False)
        self.assertTrue(notice.closed.is_set())
        ui.standby(False)
        self.assertTrue(owner.closed.is_set())

    def test_listing_expires_without_an_input_hook_or_glow(self):
        ui = self.ui
        notice = ui._WindowNotice()

        def advance(dt):
            self.now += dt
            if self.now > 2:
                self.fail("Window notice did not expire")

        notice.closed.wait = advance
        notice.run()
        self.assertEqual(len(self.layers), 2)  # badge and hidden DPI probe only
        self.assertGreater(self.layers[0].paint.call_count, 1)
        self.assertLessEqual(self.layers[0].paint.call_count, 11)
        self.assertTrue(all(layer.close.called for layer in self.layers))
        ui.physical.assert_not_called()
        self.assertFalse(self.names)

    def indicator(self, access):
        ui = self.ui
        def start(*, target, **_kwargs):
            def ready():
                target.__self__.hwnd = 1
                target.__self__.ready.set()
            return SimpleNamespace(start=ready)
        api = SimpleNamespace(Event=threading.Event, Thread=start)
        appearance = SimpleNamespace(glow="blue", cursor=True, intensity=.82, width_dip=18)
        with patch.object(ui, "threading", api), patch.dict(os.environ, SKYUSE_CURSOR="1"):
            return ui.Indicator(77, lambda: "live", appearance, access=access)

    def test_idle_observation_repaints_only_the_badge_and_never_uses_a_pointer(self):
        ui = self.ui
        bar = self.indicator("observe")
        self.assertFalse(bar.pointer.enabled)
        bar.activity_for("observe")
        bar.pointer.show("click", [30, 50])

        def advance(dt):
            self.now += dt
            if self.now > 1.5:
                bar.closed.set()

        bar.change.wait = advance
        bar.worker()
        self.assertIsNone(bar.failed)
        self.assertEqual(len(self.layers), 6)
        for edge in self.layers[:4]:
            edge.paint.assert_called_once()
            edge.reveal.assert_called_once()
        self.assertGreater(self.layers[4].paint.call_count, 6)
        self.assertLessEqual(self.layers[4].paint.call_count, 10)
        ui.physical.assert_not_called()
        self.assertFalse(self.names)

    def test_control_uses_the_verified_monitor_and_drops_cursor_on_focus_change(self):
        ui = self.ui
        bar = self.indicator("control")
        ui.edges = Mock(wraps=ui.edges)
        events = []
        def physical(out):
            out._obj.x, out._obj.y = -400, 210
            return 1
        ui.physical.side_effect = physical

        def advance(dt):
            self.now += dt
            self.assertEqual(bar.current_glow, ui.edges.call_args.args[3])
            events.append((bar.painted, bar.cursor_visible, bar.current_glow))
            if len(events) == 1:
                bar.activity_for("click")
                bar.pointer.show("click", [-400, 210])
            elif len(events) == 2:
                ui.fore.return_value = 78
            elif len(events) == 3:
                ui.minimized.return_value = 1
            else:
                bar.closed.set()

        bar.change.wait = advance
        bar.worker()
        self.assertIsNone(bar.failed)
        self.assertEqual(events, [("starting", False, "blue"), ("click", True, "pink"),
                                  ("background", False, "blue"), ("paused", False, "blue")])
        left, top, sprite = self.layers[6].paint.call_args.args
        self.assertEqual((left + sprite.width // 2, top + sprite.height // 2), (-400, 210))
        self.assertEqual(sprite.width, 2 * round(34 * 144 / 96))
        ui.show.assert_called_once_with(16, 0)
        self.assertFalse(self.names)
        self.assertIsNone(bar.hwnd)

    def test_unavailable_badge_clears_the_worker_handle(self):
        bar = self.indicator("observe")
        def broken_layer():
            layer = self.make_layer()
            if len(self.layers) == 5:
                layer.paint.side_effect = OSError("hidden")
            return layer
        self.ui.Layer = broken_layer
        bar.worker()
        self.assertEqual(bar.failed, "hidden")
        self.assertIsNone(bar.hwnd)
        self.assertTrue(all(layer.close.called for layer in self.layers))
        self.assertFalse(self.names)

    def test_pointer_moved_during_the_first_glow_paint_is_not_claimed(self):
        ui = self.ui
        bar = self.indicator("control")
        bar.pointer.show("click", [8, 25])
        coords = iter(((8, 25), (9, 25)))

        def physical(out):
            out._obj.x, out._obj.y = next(coords)
            return 1

        ui.physical.side_effect = physical
        bar.change.wait = lambda dt: bar.closed.set()
        bar.worker()
        self.assertIsNone(bar.failed)
        self.assertEqual(ui.physical.call_count, 2)
        self.layers[6].paint.assert_not_called()
        self.assertFalse(bar.cursor_visible)
