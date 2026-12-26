"""ScreenCaptureKit, AX and Quartz bridge checks with no native frameworks loaded."""
from contextlib import nullcontext
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import portable_input


class NSObject:
    def __init_subclass__(cls, protocols):
        pass


class MacBridge(unittest.TestCase):
    def setUp(self):
        self.cg, self.ax, self.appkit, self.media = Mock(), Mock(), Mock(), Mock()
        self.sc = Mock(SCStreamOutputTypeScreen=0, SCStreamFrameInfoStatus="status",
                       SCFrameStatusComplete=1)
        frameworks = dict(AppKit=self.appkit, ApplicationServices=self.ax, CoreMedia=self.media,
                          dispatch=Mock(), objc=Mock(), Quartz=self.cg, ScreenCaptureKit=self.sc,
                          Foundation=SimpleNamespace(NSObject=NSObject))
        spec = importlib.util.spec_from_file_location("mac_bridge", SCRIPTS / "desktop_macos.py")
        self.mac = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, frameworks):
            spec.loader.exec_module(self.mac)
        self.mac.platform = SimpleNamespace(mac_ver=lambda: ("14.5", (), "arm64"))
        self.mac.sleep = lambda seconds: None
        self.mac.clock = lambda: 10.
        self.driver = self.mac.Driver()


class PixelTests(MacBridge):
    def configure(self, stride=8, length=16, fmt=32):
        cg = self.cg
        cg.kCVPixelFormatType_32BGRA = 32
        cg.kCVPixelBufferLock_ReadOnly = 1
        cg.CVPixelBufferGetHeight.return_value = cg.CVPixelBufferGetWidth.return_value = 2
        cg.CVPixelBufferGetPixelFormatType.return_value = fmt
        cg.CVPixelBufferGetBytesPerRow.return_value = stride
        cg.CVPixelBufferGetDataSize.return_value = length
        cg.CVPixelBufferLockBaseAddress.return_value = 0
        return cg.CVPixelBufferGetBaseAddress.return_value.as_buffer

    def test_packed_and_padded_bgra_are_copied_before_unlock(self):
        expected = bytes(range(16))
        for padding in (0, 8):
            with self.subTest(padding=padding):
                self.cg.reset_mock()
                data = bytearray(expected[:8] + b"!" * padding + expected[8:] + b"!" * padding)
                base = self.configure(8 + padding, len(data))
                base.return_value = memoryview(data)
                def overwrite(buffer, flag):
                    data[:] = bytes(len(data))
                self.cg.CVPixelBufferUnlockBaseAddress.side_effect = overwrite
                buffer = object()
                actual = self.mac.pixels(buffer, (2, 2))
                self.assertEqual(actual, expected)
                self.cg.CVPixelBufferLockBaseAddress.assert_called_once_with(buffer, 1)
                self.cg.CVPixelBufferUnlockBaseAddress.assert_called_once_with(buffer, 1)
                base.assert_called_once_with(len(data))

    def test_invalid_dimensions_format_or_stride_never_lock(self):
        for fields, size in (({}, (2, 3)), (dict(fmt=24), (2, 2)), (dict(stride=7), (2, 2)),
                             (dict(stride=16, length=31), (2, 2))):
            with self.subTest(fields=fields, size=size), self.assertRaises(RuntimeError):
                self.configure(**fields)
                self.mac.pixels(object(), size)
        self.cg.CVPixelBufferLockBaseAddress.assert_not_called()
        self.cg.CVPixelBufferGetBaseAddress.assert_not_called()

    def test_lock_failure_is_never_unlocked_but_read_failure_always_is(self):
        base = self.configure()
        buffer = object()
        self.cg.CVPixelBufferLockBaseAddress.return_value = -1
        with self.assertRaises(RuntimeError):
            self.mac.pixels(buffer, (2, 2))
        base.assert_not_called()
        self.cg.CVPixelBufferUnlockBaseAddress.assert_not_called()
        self.cg.CVPixelBufferLockBaseAddress.return_value = 0
        base.side_effect = RuntimeError("synthetic read failure")
        with self.assertRaises(RuntimeError):
            self.mac.pixels(buffer, (2, 2))
        self.cg.CVPixelBufferUnlockBaseAddress.assert_called_once_with(buffer, 1)

    def test_sink_ignores_invalid_or_incomplete_samples_and_closes_on_read_error(self):
        base = self.configure()
        base.return_value = bytes(range(16))
        sink = self.mac.SkyUseCaptureSink()
        sink.feed = Mock(size=(2, 2))
        sink.feed.closed.is_set.return_value = False
        output = sink.stream_didOutputSampleBuffer_ofType_
        valid = self.media.CMSampleBufferIsValid
        attachments = self.media.CMSampleBufferGetSampleAttachmentsArray
        valid.return_value = False
        output(None, object(), 0)
        valid.return_value = True
        for status in ([], [{"status": 0}]):
            attachments.return_value = status
            output(None, object(), 0)
        attachments.return_value = [{"status": 1}]
        output(None, object(), 2)
        sink.feed.push.assert_not_called()
        output(None, object(), 0)
        sink.feed.push.assert_called_once_with(bytes(range(16)), 10.)
        base.side_effect = RuntimeError("synthetic read failure")
        output(None, object(), 0)
        sink.feed.close.assert_called_once()
        sink.feed.push.assert_called_once()

    def test_missing_capture_permission_does_not_initiate_capture_or_prompt(self):
        self.cg.CGPreflightScreenCaptureAccess.return_value = False
        with self.assertRaises(RuntimeError):
            self.driver.windows()
        with self.assertRaises(RuntimeError):
            self.mac.Capture(object(), Mock())
        self.cg.CGWindowListCopyWindowInfo.assert_not_called()
        self.cg.CGRequestScreenCaptureAccess.assert_not_called()
        self.assertFalse(self.sc.SCShareableContent.mock_calls)


class FocusAndInputTests(MacBridge):
    def setUp(self):
        super().setUp()
        cg, ax = self.cg, self.ax
        cg.configure_mock(kCGWindowBounds="bounds", kCGWindowNumber="number", kCGWindowOwnerPID="pid",
                          kCGWindowOwnerName="owner", kCGWindowName="title", kCGWindowLayer="layer",
                          kCGWindowIsOnscreen="visible", kCGWindowAlpha="alpha",
                          kCGWindowListOptionOnScreenOnly=1, kCGWindowListExcludeDesktopElements=2,
                          kCGEventFlagMaskCommand=4, kCGEventFlagMaskShift=8)
        self.meta = dict(number=41, pid=80, owner="Example", title="Panel", layer=0, visible=True,
                         bounds=dict(X=-250, Y=20, Width=200, Height=130))
        self.window = self.mac.window_info(self.meta)
        cg.CGWindowListCopyWindowInfo.return_value = [self.meta]
        self.front = self.appkit.NSWorkspace.sharedWorkspace().frontmostApplication()
        self.front.processIdentifier.return_value = 80
        self.root = dict(AXRole="AXWindow", AXTitle="Panel", AXPosition=(-250, 20), AXSize=(200, 130))
        self.field = dict(AXRole="AXTextField", AXWindow=self.root, AXIdentifier="A")
        self.app = dict(AXWindows=[self.root], AXFocusedWindow=self.root, AXFocusedUIElement=self.field)
        ax.kAXErrorSuccess = 0
        ax.AXIsProcessTrusted.return_value = True
        ax.AXUIElementCreateApplication.return_value = self.app
        ax.AXUIElementCopyAttributeValue.side_effect = lambda node, key, _: (
            (0, node[key]) if key in node else (-1, None))
        ax.AXValueGetValue.side_effect = lambda v, kind, _: (True, v)
        cg.CGPreflightListenEventAccess.return_value = cg.CGPreflightPostEventAccess.return_value = True
        cg.CGEventGetLocation.return_value = SimpleNamespace(x=-220, y=60)
        cg.CGEventSourceButtonState.return_value = cg.CGEventSourceKeyState.return_value = False
        cg.CGEventCreateKeyboardEvent.side_effect = lambda _, key, down: dict(key=key, down=down)
        cg.CGEventSetFlags.side_effect = lambda event, flags: event.update(flags=flags)
        cg.CGEventKeyboardSetUnicodeString.side_effect = lambda e, units, text: e.update(units=units, text=text)

    def guard(self):
        # Exercise the real validation and per-character guard without OS events or a timer thread.
        feed = Mock()
        feed.closed.is_set.return_value = False
        with patch.object(portable_input, "threading", SimpleNamespace(RLock=nullcontext, Thread=Mock())):
            return portable_input.Guard(self.driver, self.window, feed, lambda: 100.)

    def posted(self):
        return [call.args[1] for call in self.cg.CGEventPost.call_args_list]

    def test_foreground_needs_matching_process_title_and_geometry(self):
        self.assertEqual(self.driver.foreground(), 41)
        self.front.processIdentifier.return_value = 81
        self.assertEqual(self.driver.foreground(), 0)
        self.front.processIdentifier.return_value = 80
        for change in (dict(AXTitle="Other"), dict(AXPosition=(-247, 20)), dict(AXSize=None)):
            self.app["AXFocusedWindow"] = dict(self.root, **change)
            self.assertEqual(self.driver.foreground(), 0)

    def test_window_reuse_or_invisibility_never_preserves_identity(self):
        self.assertEqual(self.window.token, "41.80")
        self.assertEqual(self.driver.current(self.window), self.window)
        for change in (dict(pid=81), dict(number=42), dict(owner="Other"), dict(visible=False), dict(layer=1)):
            self.cg.CGWindowListCopyWindowInfo.return_value = [dict(self.meta, **change)]
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                self.driver.current(self.window)

    def test_duplicate_windows_never_trigger_raise_or_input(self):
        self.app["AXWindows"].append(dict(self.root, AXPosition=(-249, 21)))
        with self.assertRaises(RuntimeError):
            self.driver.activate(self.window)
        with self.assertRaises(RuntimeError):
            self.driver.access(self.window, focus=True)
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.cg.CGEventPost.assert_not_called()

    def test_accessibility_excludes_hidden_private_and_editable_nodes_and_offsets_boxes(self):
        item = dict(AXTitle="Choice", AXRole="AXButton", AXPosition=(-230, 40), AXSize=(40, 15))
        self.root["AXChildren"] = [item, dict(item, AXHidden=True), dict(item, AXProtectedContent=True),
                                   dict(item, AXRole="AXTextField")]
        self.assertEqual(self.driver.access(self.window),
                         [dict(label="Choice", role="AXButton", box=[20, 20, 40, 15])])

    def test_keyboard_permissions_esc_and_unrelated_held_keys_block_input(self):
        for check in (self.ax.AXIsProcessTrusted, self.cg.CGPreflightListenEventAccess,
                      self.cg.CGPreflightPostEventAccess):
            check.return_value = False
            with self.assertRaises(ValueError), self.guard().arm():
                self.fail("Missing permission")
            check.return_value = True
        for pressed in (53, 12):
            self.cg.CGEventSourceKeyState.side_effect = lambda state, code: code == pressed
            with self.assertRaises(RuntimeError), self.guard().arm():
                self.fail("Manual control")
        self.cg.CGEventPost.assert_not_called()

    def test_tab_navigation_holds_physical_control_and_never_command(self):
        from skydive_pipeline.local_commands import parse
        self.cg.kCGEventFlagMaskControl = 16
        guard = self.guard()
        guard.feed.closed.wait.return_value = False
        with patch.object(sys, "platform", "darwin"), guard.arm():
            for text in ("Next tab", "Previous tab"):
                step, = parse(text, ())
                portable_input.validate(step)
                guard.keyboard(step)
            for key in ("ctrl+tab", "ctrl+shift+tab", "control+w"):
                with self.assertRaises(ValueError):
                    portable_input.validate(dict(action="key", key=key))
        events = self.posted()
        self.assertEqual([(e["key"], e["flags"]) for e in events if e["down"]],
                         [(59, 16), (48, 16), (59, 16), (56, 24), (48, 24)])
        self.assertFalse(any(e["flags"] & 4 for e in events))
        self.assertFalse(self.driver.held)

    def test_unicode_lengths_are_utf16_units_on_both_down_and_up(self):
        guard = self.guard()
        with guard.arm():
            guard.keyboard(dict(action="type", text="Ü🙂中"))
        self.assertEqual(self.posted(), [dict(key=0, down=down, flags=0, units=n, text=char)
                                         for char, n in (("Ü", 1), ("🙂", 2), ("中", 1))
                                         for down in (True, False)])

    def test_field_switch_after_first_character_blocks_remaining_text(self):
        def switch(_, event):
            if not event["down"]:
                self.app["AXFocusedUIElement"] = dict(self.field, AXIdentifier="B")
        self.cg.CGEventPost.side_effect = switch
        guard = self.guard()
        with self.assertRaises(RuntimeError), guard.arm():
            guard.keyboard(dict(action="type", text="AB"))
        self.assertEqual([event["text"] for event in self.posted()], ["A", "A"])

    def test_unsuitable_or_foreign_keyboard_target_receives_no_text(self):
        other = dict(self.root, AXTitle="Other")
        for change in (dict(AXSubrole="AXSecureTextField"), dict(AXProtectedContent=True),
                       dict(AXWindow=other), dict(AXRole="AXButton"), dict(AXWindow=None),
                       dict(AXHidden=True), dict(AXEnabled=False)):
            with self.subTest(change=change):
                self.app["AXFocusedUIElement"] = dict(self.field, **change)
                guard = self.guard()
                with self.assertRaises(RuntimeError), guard.arm():
                    guard.keyboard(dict(action="type", text="X"))
                self.cg.CGEventPost.assert_not_called()

    def test_pointer_bounds_and_overlapping_window_from_same_process(self):
        guard = self.guard()
        with guard.arm():
            for point in ((-1, 0), (0, -1), (200, 0), (0, 130)):
                with self.assertRaises(ValueError):
                    guard.move(point)
        self.assertTrue(self.driver.hit(self.window))
        self.cg.CGWindowListCopyWindowInfo.return_value = [dict(self.meta, number=42), self.meta]
        self.assertFalse(self.driver.hit(self.window))
        self.cg.CGEventPost.assert_not_called()

    def test_only_exact_mouse_transparent_panel_can_be_skipped(self):
        overlay=dict(self.meta,pid=82,number=43,layer=3)
        self.cg.CGWindowListCopyWindowInfo.return_value=[overlay,self.meta]
        for self.driver.cursor_owner in ((81,43),(82,41),(0,0)):
            self.assertFalse(self.driver.hit(self.window))
        self.driver.cursor_owner=(82,43)
        self.assertTrue(self.driver.hit(self.window))
        self.cg.CGEventPost.assert_not_called()


if __name__ == "__main__":
    unittest.main()
