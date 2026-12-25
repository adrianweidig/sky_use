"""Neutral displays only. Never enumerate the user's monitors, invoke OCR or open a window."""
import base64
import ctypes
from io import BytesIO
from pathlib import Path
import struct
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "scripts"))
from skydive_pipeline import desktop_source as screen
from skydive_pipeline import desktop_source_windows as win
from skydive_pipeline import companion_overlay as overlay
from skydive_pipeline.watcher import DecisionStream
from skydive_pipeline.frames import RegionStream
from skydive_pipeline.session_end import End


PRIMARY = ("10/DISPLAY3", True, (0, 0, 3840, 2160))
SECOND = ("11/DISPLAY1", False, (-1920, -180, 1920, 1080))
DISPLAYS = [SECOND, PRIMARY]


def pixels(bounds, size):
    return b"\x18\x55\xd2\0" * (size[0] * size[1])


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.backend = Mock()
        self.backend.monitors.return_value = DISPLAYS
        self.backend.active.return_value = True
        self.backend.cancelled.return_value = False
        self.backend.read.side_effect = pixels
        provider = patch.object(screen, "_backend", return_value=self.backend)
        self.factory = provider.start()
        self.addCleanup(provider.stop)
        self.desktop, self.main, self.left = screen.list_sources()

    def source(self, target=None):
        value = screen.DesktopSource((target or self.left)["id"], share_screen=True)
        self.addCleanup(value.close)
        return value

    def start(self, target=None):
        value = self.source(target)
        value.bind_indicator(lambda: True)
        result = value.invoke("skyuse_start", window=value.source, activate=False)
        self.assertEqual(value.token, result["session"])
        for receipt in (result, result["stream"]):
            self.assertTrue(receipt["read_only"])
            self.assertFalse(receipt["input"])
            self.assertEqual("observe", receipt["access"])
        self.assertFalse(hasattr(value, "_input_owner"))
        return value

    def test_metadata_only_with_negative_coordinates(self):
        self.assertEqual(self.desktop["bounds"], [-1920, -180, 5760, 2340])
        self.assertEqual(self.desktop["indicator_bounds"], [0, 0, 3840, 2160])
        self.assertEqual(self.main["index"], 3)
        self.assertTrue(self.main["primary"])
        self.assertEqual(self.left["bounds"], list(SECOND[2]))
        self.assertEqual(screen.list_sources(), screen._choices(reversed(DISPLAYS)))
        self.assertNotIn("DISPLAY", repr(screen.list_sources()))
        self.backend.reserve.assert_not_called()
        self.backend.read.assert_not_called()

    def test_unsupported_ambiguous_and_oversized_sources(self):
        for invalid in ([], [SECOND], [PRIMARY, PRIMARY], [PRIMARY, ("a", False, (2400, 0, 1800, 800))]):
            self.assertEqual([], screen._choices(invalid))
        self.backend.monitors.return_value = [PRIMARY, ("a", False, (-18000, 0, 1000, 800))]
        self.assertEqual(["monitor", "monitor"], [s["kind"] for s in screen.list_sources()])
        self.factory.side_effect = OSError("no display")
        self.assertEqual([], screen.list_sources())
        with self.assertRaises(OSError):
            self.source()
        self.backend.read.assert_not_called()

    def test_explicit_consent_visible_indicator_and_no_fallback(self):
        self.factory.reset_mock()
        for source, opt_in in ((self.main["id"], False), (self.left["id"], 1), ("desktop", True), ("1.2", True)):
            with self.assertRaises(ValueError):
                screen.DesktopSource(source, share_screen=opt_in)
        self.factory.assert_not_called()
        value = self.source()
        with self.assertRaises(ValueError):
            value.invoke("skyuse_start", window=value.source)
        value.bind_indicator(lambda: False)
        for args in (dict(activate=True), dict(access="control"), dict(apply=True), dict(success_label="Go")):
            with self.assertRaises(ValueError):
                value.invoke("skyuse_start", window=value.source, **args)
        with self.assertRaises(ValueError):
            value.invoke("skyuse_start", window=self.main["id"])
        self.backend.reserve.assert_not_called()
        with self.assertRaises(RuntimeError):
            value.invoke("skyuse_start", window=value.source)
        self.backend.close.assert_called_once()
        self.assertEqual(End.INDICATOR, value.end_reason)
        self.backend.monitors.return_value = [PRIMARY]
        with self.assertRaisesRegex(RuntimeError, "screen_changed"):
            self.source(self.main)
        self.backend.read.assert_not_called()

    def test_operations_are_session_bound_and_read_only(self):
        value = self.start()
        for name, args in (
            ("skyuse_run", dict(apply=True, plan=[dict(action="focus")])),
            ("skyuse_run", dict(apply=False, plan=[dict(action="click")])),
            ("skyuse_inspect", dict(ocr=False)),
            ("skyuse_observe", dict(verify_goal=True)),
            ("skyuse_observe", dict(preview=True, region=[-1, 0, 1920, 1080])),
            ("skyuse_observe", dict(preview=True, region=[0, 0, 1920, 1080], activate=True)),
        ):
            with self.assertRaises(ValueError):
                value.invoke(name, session=value.token, **args)
        with self.assertRaises(ValueError):
            value.invoke("skyuse_stop", session="other")
        self.assertEqual(value.source, value.invoke("skyuse_status", session=value.token)["window"])
        self.backend.read.assert_not_called()
        value.invoke("skyuse_stop", session=value.token)
        with self.assertRaises(ValueError):
            value.invoke("skyuse_start", window=value.source)
        self.backend.close.assert_called_once()

    def test_sample_watcher_and_jpeg_observe_the_same_bound_rectangle(self):
        value = self.start()
        region = [0, 0, 1920, 1080]
        value.target["bounds"][0] = 123  # a UI copy is never a mutable capture instruction
        sample = RegionStream(value.dll, value.generation, region, (144, 90))
        self.assertEqual(pixels(None, (144, 90)), sample.next())
        self.backend.read.assert_called_once_with(SECOND[2], (144, 90))
        with self.assertRaises(ValueError):
            RegionStream(value.dll, value.generation + 1, region, (144, 90))
        data = value.invoke("skyuse_observe", session=value.token, preview=True, region=region, timeout_ms=150)
        self.backend.read.assert_called_with(SECOND[2], (1024, 576))
        self.assertEqual(region, data["preview"]["region"])
        self.assertGreater(data["preview"]["frame"], sample.frame)
        self.assertRegex(data["preview"]["anchor"], r"^[0-9a-f]{16}$")
        with Image.open(BytesIO(base64.b64decode(data["_preview_jpeg"], validate=True))) as image:
            self.assertEqual((1024, 576), image.size)
            self.assertGreater(image.getpixel((0, 0))[0], 200)
        value.close("local interrupt")
        self.assertIsNone(value.foreground())
        self.assertTrue(value.dll.sky_watch(0))
        with self.assertRaises(RuntimeError):
            sample.next()

    def test_full_desktop_ocr_projects_edges_and_preserves_ambiguity(self):
        value = self.start(self.desktop)
        self.backend.ocr.return_value = [("Go", (512, 0, 768, 90)), ("go", (0, 0, 128, 40)),
                                         ("Go home", (0, 0, 36, 20))]
        region = [0, 0, 5760, 2340]
        data = value.invoke("skyuse_inspect", session=value.token, region=region, ocr=True, match=" go ")
        self.backend.read.assert_called_once_with((-1920, -180, 5760, 2340), (4096, 1664))
        self.assertEqual(2, data["count"])
        self.assertEqual([720, 0, 360, 127], data["targets"][0]["box"])
        self.assertNotIn("anchor", data["targets"][0])
        self.assertNotIn("_preview_jpeg", data)

    def test_do_not_publish_frame_across_hotplug_or_lock(self):
        value = self.start()
        view = value.frames([0, 0, 1920, 1080], (144, 90))

        def change_during_capture(bounds, size):
            self.backend.monitors.return_value = [PRIMARY, ("new", False, SECOND[2])]
            return pixels(bounds, size)

        self.backend.read.side_effect = change_during_capture
        with self.assertRaises(RuntimeError):
            view.next()
        self.assertIsNone(view.pixels)
        self.assertEqual(End.CAPTURE, value.end_reason)
        self.backend.monitors.return_value = DISPLAYS
        with self.assertRaises(RuntimeError):
            value.check()
        value.close()
        locked = self.start()
        self.backend.active.return_value = False
        with self.assertRaises(RuntimeError):
            locked.check()
        self.assertEqual(End.DESKTOP, locked.end_reason)
        self.assertEqual(1, self.backend.read.call_count)

    def test_manual_stop_does_not_need_another_frame(self):
        value = self.start()
        self.backend.cancelled.return_value = True
        self.assertTrue(value.closed.wait(.5))
        self.assertEqual(End.MANUAL, value.end_reason)
        self.backend.read.assert_not_called()

    def test_watch_uses_opaque_identity_and_cannot_switch_or_connect_remotely(self):
        value = self.start()
        watcher = DecisionStream.__new__(DecisionStream)
        watcher.dll, watcher.initial, watcher.remote = value.dll, value.source, False
        watcher.region, watcher.lock = [0, 0, 1920, 1080], threading.Lock()
        state = value.invoke("skyuse_status", session=value.token)
        watcher._attach(state)
        stream, identity = watcher.source
        self.assertEqual(value.foreground(), identity)
        self.assertEqual((768, 432), stream.size)
        for invalid in (dict(window=self.main["id"]), dict(input=True), dict(is_screen=False)):
            with self.assertRaises(ValueError):
                watcher.switch(dict(state, **invalid))
            self.assertIsNone(watcher.source)
        watcher.remote = True
        with self.assertRaises(ValueError):
            watcher._attach(state)
        self.backend.read.assert_not_called()

    def test_badge_uses_real_monitor_and_guides_use_virtual_coordinates(self):
        opts = SimpleNamespace(screen=self.desktop["id"], indicator_bounds=self.desktop["indicator_bounds"],
                               lang="de", apply=False)
        layers = [Mock(dpi=96) for _ in range(4)]
        label, mark, ink, card = layers
        label.ui.visible.return_value = True
        label.ui.minimized.return_value = False
        with patch.object(overlay, "_layer", side_effect=layers) as create, \
                patch.object(overlay, "sys", SimpleNamespace(platform="win32")):
            hud = overlay.Overlay(opts)
            self.addCleanup(hud.close)
            self.assertFalse(hud.visible())
            hud.update(self.desktop["bounds"], "awake", True, (120, 200),
                       ("highlight", (40, 100), (180, 260)), "Synthetic")
            self.assertTrue(hud.visible())
            self.assertEqual((3548, 2098), label.draw.call_args.args[:2])
            self.assertEqual((-1840, -20), mark.draw.call_args.args[:2])
            self.assertEqual((-1880, -80), ink.draw.call_args.args[:2])
            self.assertGreater(card.draw.call_args.args[0], 3000)
            for args in create.call_args_list:
                self.assertEqual(tuple(PRIMARY[2]), args.args[0])
            label.ui.visible.return_value = False
            self.assertFalse(hud.visible())
            hud.hide()
            label.ui.visible.return_value = True
            self.assertFalse(hud.visible())
        for key in ("awake", "speaking", "paused", "listening", "working", "needs_input"):
            self.assertEqual(len(overlay._LOCALES), len(overlay._LABELS[key]))

    def test_windows_layers_exclude_themselves_only_for_screen_sharing(self):
        ui = Mock()
        ui.geometry.return_value = (*SECOND[2], 144)
        with patch.dict(sys.modules, indicator=ui):
            layer = overlay._Windows(100)
            ui.api.assert_not_called()
            layer.close()
            layer = overlay._Windows(SECOND[2])
            ui.api.return_value.assert_called_once_with(layer.win.hwnd, 0x11)
            ui.geometry.assert_called_with(None, layer.win.hwnd, point=SECOND[2][:2])
            layer.close()


class WindowsBindings(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows structure layout")
    def test_monitor_metadata_and_dpi_restore_without_opening_a_capture(self):
        class Monitor(ctypes.Structure):
            _fields_ = [("size", win.W.DWORD), ("box", win.W.RECT), ("work", win.W.RECT), ("flags", win.W.DWORD)]

        def display(handle, info):
            record = info._obj
            record.device = "DISPLAY3"
            record.flags = 1
            record.box = win.W.RECT(0, 0, 3840, 2160)
            return True

        ui = Mock(Monitor=Monitor)
        ui.api.side_effect = lambda *a: Mock()
        ui.checked.side_effect = lambda x: x
        ui.infoOf.side_effect = display
        with patch.dict(sys.modules, indicator=ui), patch.object(win.C, "WinDLL"):
            backend = win.Windows()
            backend.dpi.return_value = 170
            backend.enumerate.side_effect = lambda a, b, cb, c: cb(10, None, None, 0)
            self.assertEqual([PRIMARY], backend.monitors())
            backend.dpi.assert_called_with(170)
            backend.get_dc.assert_not_called()
            self.assertEqual(104, ctypes.sizeof(backend.monitor_info))

    def test_gdi_never_copies_neighbouring_screen_and_releases_handles_on_failure(self):
        # Supply all handles, memory and API calls. Do not initialize the real OS backend.
        backend = win.Windows.__new__(win.Windows)
        ui = backend.ui = Mock()

        def checked(value):
            if not value:
                raise OSError()
            return value

        raw = ctypes.create_string_buffer(pixels(None, (8, 8)))

        def dib(_dc, header, _format, bits, *_):
            self.assertEqual([40, 8, -8, 0x200001], list(header[:4]))
            bits._obj.value = ctypes.addressof(raw)
            return 33

        ui.checked, ui.makeDib = checked, dib
        ui.createDC.return_value = 22
        ui.select.return_value = 44
        backend.dpi = Mock(return_value=6)
        backend.get_dc = Mock(return_value=11)
        backend.release_dc = Mock()
        backend.mode = backend.origin = backend.flush = Mock(return_value=True)
        backend.stretch = Mock(side_effect=[True, False])
        self.assertEqual(pixels(None, (8, 8)), backend.read(SECOND[2], (8, 8)))
        backend.stretch.assert_called_once_with(22, 0, 0, 8, 8, 11, *SECOND[2], 0x40CC0020)
        with self.assertRaises(OSError):
            backend.read(SECOND[2], (8, 8))
        for call in (ui.release, ui.deleteDC, backend.release_dc):
            self.assertEqual(2, call.call_count)
        backend.dpi.assert_called_with(6)

    def test_windows_ocr_uses_binary_stdin_and_a_fixed_hidden_process(self):
        backend = win.Windows.__new__(win.Windows)
        backend.ui = Mock()

        def directory(buf, _):
            buf.value = "system"
            return len(buf.value)

        backend.ui.K.GetSystemDirectoryW.side_effect = directory
        with patch.object(win.subprocess, "run", return_value=Mock(stdout=b'[]')) as run:
            self.assertEqual([], backend.ocr(b"seed", (1, 1)))
        args, kwargs = run.call_args
        self.assertNotIn("seed", str(args))
        self.assertEqual(struct.pack("<ii", 1, 1) + b"seed", kwargs["input"])
        self.assertIn("-NoProfile", args[0])
        self.assertEqual(0x08000000, kwargs["creationflags"])


if __name__ == "__main__":
    unittest.main()
