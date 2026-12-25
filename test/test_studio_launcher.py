"""Exercise user launchers under private temporary directories without opening them."""
from __future__ import annotations

from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import plistlib
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import studio_launcher as shortcut


class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "Studio Test Ö' & $%"
        self.studio = self.home / "scripts/skyuse_studio.py"
        self.studio.parent.mkdir(parents=True)
        self.studio.write_bytes(b"# Neutral fixture")
        for suffix in ("Scripts/pythonw.exe", "bin/python"):
            binary = self.home / "pipeline-venv" / suffix
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"fixture")
            binary.chmod(0o700)
        for mock in (patch.dict(os.environ, {"APPDATA": str(self.root / "Menu"),
                                            "XDG_DATA_HOME": str(self.root / "XDG")}),
                     patch.object(Path, "home", return_value=self.root),
                     patch.object(subprocess, "Popen", side_effect=AssertionError("No subprocesses"))):
            mock.start()
            self.addCleanup(mock.stop)

    def invoke(self, action, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = shortcut.cli(self.home, [action])
        self.assertEqual(code, expected, err.getvalue())
        record = json.loads(err.getvalue() if expected else out.getvalue())
        self.assertNotIn(str(self.root), str(record))
        return record

    @unittest.skipUnless(os.name == "nt", "Windows COM integration")
    def test_native_windows_link_and_multisize_icon(self):
        entry, files = shortcut._layout(self.home)
        self.assertTrue(entry.is_relative_to(self.root))
        self.assertFalse(self.invoke("status")["installed"])
        self.assertTrue(self.invoke("install")["installed"])
        raw = entry.read_bytes()
        self.assertTrue(raw.startswith(bytes.fromhex("4c0000000114020000000000c000000000000046")))
        args = subprocess.list2cmdline(["-I", "-B", "-X", "utf8", str(self.studio)])
        for expected in ("pythonw.exe", args, str(files["icon"]), "SkyUse Studio", shortcut.IDENTIFIER):
            self.assertTrue(expected.encode("utf-16le") in raw)
        with Image.open(files["icon"]) as icon:
            self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= icon.ico.sizes())
        self.assertTrue(self.invoke("install")["installed"])
        self.assertEqual(entry.read_bytes(), raw)
        self.assertFalse(self.invoke("remove")["installed"])
        self.assertFalse(entry.exists())
        self.assertFalse(files["icon"].exists())

    @patch.object(sys, "platform", "win32")
    def test_registered_shortcut_directs_to_installed_apps_first(self):
        from skydive_pipeline import studio_installation
        self.home = self.root / "SkyUse"
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}), \
             patch.object(shortcut, "_payload", return_value={"entry": b"link", "icon": b"picture"}), \
             patch.object(studio_installation, "_Registry") as registry:
            self.home.mkdir()
            self.invoke("install")
            entry, _ = shortcut._layout(self.home)
            registry.return_value.read.return_value = {"component": "registered"}
            self.assertIn("launcher unregister", self.invoke("remove", 1)["error"])
            self.assertEqual(entry.read_bytes(), b"link")
            registry.return_value.read.side_effect = PermissionError()
            self.assertIn("Installed apps", self.invoke("remove", 1)["error"])
            self.assertTrue(entry.exists())
            registry.return_value.read.side_effect = None
            registry.return_value.read.return_value = None
            self.assertFalse(self.invoke("remove")["installed"])
            registry.return_value.remove.assert_not_called()

    @patch.object(sys, "platform", "win32")
    def test_windows_process_identity_matches_the_link(self):
        shell = Mock()
        identify = shell.SetCurrentProcessExplicitAppUserModelID
        identify.return_value = 0
        with patch.object(shortcut.ctypes, "WinDLL", create=True, return_value=shell):
            self.assertTrue(shortcut.identify_windows_process())
            identify.assert_called_once_with(shortcut.IDENTIFIER)
            identify.return_value = -1
            self.assertFalse(shortcut.identify_windows_process())

    @patch.object(sys, "platform", "win32")
    def test_upgrade_refreshes_only_verified_old_windows_links(self):
        marker = self.home / ".studio-shortcut.json"
        entry, files = shortcut._layout(self.home)
        with patch.object(shortcut, "_payload", return_value={"entry": b"old", "icon": b"icon"}):
            self.invoke("install")
        receipt = json.loads(marker.read_bytes())
        receipt.pop("app_id")
        marker.write_text(json.dumps(receipt), encoding="utf-8")
        with patch.object(shortcut, "_payload", return_value={"entry": b"new", "icon": b"other"}) as payload:
            self.assertTrue(self.invoke("install")["installed"])
            self.assertEqual(entry.read_bytes(), b"new")
            self.assertEqual(files["icon"].read_bytes(), b"icon")
            self.assertEqual(json.loads(marker.read_bytes())["app_id"], shortcut.IDENTIFIER)
            self.invoke("install")
            payload.assert_called_once()
            entry.write_bytes(b"edited")
            self.invoke("install", 1)
            self.assertEqual(entry.read_bytes(), b"edited")

    @patch.object(sys, "platform", "linux")
    def test_xdg_entry_and_escaping(self):
        entry, files = shortcut._layout(self.home)
        self.assertTrue(entry.is_relative_to(self.root))
        self.assertFalse(entry.parent.exists())
        self.assertEqual(self.invoke("status")["status"], "absent")
        self.assertFalse(entry.parent.exists())
        self.assertTrue(self.invoke("install")["installed"])
        raw = entry.read_text(encoding="utf-8")
        self.assertIn("Type=Application\n", raw)
        self.assertIn("Terminal=false\n", raw)
        self.assertIn('" "-I" "-B" "-X" "utf8" "', raw)
        self.assertIn('skyuse_studio.py"', raw)
        self.assertIn("\\\\$%%", raw)
        self.assertNotIn("sh -c", raw)
        self.assertEqual(raw.count("\nExec="), 1)
        with Image.open(files["icon"]) as img:
            self.assertEqual(img.size, (1024, 1024))
            self.assertEqual(img.mode, "RGBA")
            self.assertEqual(img.getpixel((0, 0))[3], 0)
            self.assertEqual(img.getpixel((360, 435)), (255, 129, 179, 255))
        self.assertFalse(self.invoke("remove")["installed"])
        self.assertEqual(self.invoke("remove")["status"], "absent")

    @patch.object(sys, "platform", "darwin")
    def test_mac_user_bundle_and_exact_arguments(self):
        entry, files = shortcut._layout(self.home)
        self.assertTrue(entry.is_relative_to(self.root))
        self.assertEqual(self.invoke("install")["status"], "installed")
        info = plistlib.loads(files["info"].read_bytes())
        self.assertEqual(info["CFBundleExecutable"], files["entry"].name)
        self.assertEqual(info["CFBundleIconFile"], files["icon"].name)
        self.assertEqual(info["CFBundlePackageType"], "APPL")
        self.assertEqual(files["icon"].read_bytes()[:4], b"icns")
        launcher = files["entry"].read_text("utf-8").splitlines()
        self.assertEqual(launcher[0], "#!/bin/sh")
        self.assertEqual(shlex.split(launcher[1]), [
            "exec", str(self.home / "pipeline-venv/bin/python"), "-I", "-B", "-X", "utf8", str(self.studio)])
        other = entry / "foreign"
        other.write_bytes(b"keep")
        self.invoke("remove", 1)
        self.assertEqual(other.read_bytes(), b"keep")
        other.unlink()
        self.assertFalse(self.invoke("remove")["installed"])
        self.assertFalse(entry.exists())

    @patch.object(sys, "platform", "linux")
    def test_modified_files_are_never_overwritten_or_removed(self):
        entry, files = shortcut._layout(self.home)
        self.assertTrue(entry.is_relative_to(self.root))
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"keep existing")
        self.assertEqual(self.invoke("status")["status"], "conflict")
        for action in ("install", "remove"):
            self.invoke(action, 1)
            self.assertEqual(entry.read_bytes(), b"keep existing")
        entry.unlink()
        self.invoke("install")
        files["icon"].write_bytes(b"keep changed")
        self.invoke("remove", 1)
        self.assertTrue(entry.exists())
        self.assertEqual(files["icon"].read_bytes(), b"keep changed")

    @patch.object(sys, "platform", "linux")
    def test_missing_runtime_or_incomplete_installation(self):
        self.studio.unlink()
        self.invoke("install", 1)
        self.studio.write_bytes(b"fixture")
        self.invoke("install")
        entry, files = shortcut._layout(self.home)
        self.assertTrue(entry.is_relative_to(self.root))
        entry.unlink()
        self.assertEqual(self.invoke("status")["status"], "incomplete")
        self.invoke("install", 1)
        self.invoke("remove")
        self.assertFalse(files["icon"].exists())

    @patch.object(sys, "platform", "linux")
    def test_reject_relative_or_control_character_targets(self):
        for value in ("relative", str(self.root / "bad\nExec=wrong")):
            with patch.dict(os.environ, {"XDG_DATA_HOME": value}):
                self.invoke("install", 1)
        for size in (-1, 0, 1025):
            with self.assertRaises(ValueError):
                shortcut.icon_image(size)


class WindowsIconTests(unittest.TestCase):
    def setUp(self):
        self.root, self.user = Mock(), Mock()
        self.root.winfo_id.return_value = 81
        self.user.GetAncestor.return_value = 93
        self.user.GetDpiForWindow.return_value = 192
        self.user.GetSystemMetricsForDpi.side_effect = lambda key,dpi: {49: 32, 11: 64}[key]
        self.pid = os.getpid()
        self.handles = {0: 123, 1: 456}
        base = 1 << (shortcut.ctypes.sizeof(shortcut.ctypes.c_void_p)*8 - 3)
        self.icons = (base + 1, base + 2)
        self.user.CreateIconFromResourceEx.side_effect = self.icons

        def owner(hwnd, ref):
            ref._obj.value = self.pid
            return 7

        def send(hwnd, msg, kind, value):
            self.assertEqual(hwnd, 93)
            current = self.handles[kind]
            if msg == 0x0080:
                self.handles[kind] = value
            else:
                self.assertEqual(msg, 0x007F)
            return current

        self.user.GetWindowThreadProcessId.side_effect = owner
        self.user.SendMessageW.side_effect = send

    def apply(self):
        with patch.object(sys, "platform", "win32"), patch.object(
                shortcut.ctypes, "WinDLL", create=True, return_value=self.user):
            return shortcut.set_windows_icons(self.root)

    def test_outer_hwnd_receives_dpi_scaled_small_and_big_handles(self):
        release = self.apply()
        self.user.GetAncestor.assert_called_once_with(81, 2)
        self.user.GetDpiForWindow.assert_called_once_with(93)
        sizes = [(item.args[4], item.args[5]) for item in self.user.CreateIconFromResourceEx.call_args_list]
        self.assertEqual(sizes, [(32, 32), (64, 64)])
        self.assertEqual(self.handles, dict(enumerate(self.icons)))
        self.assertIs(self.user.SendMessageW.restype, shortcut.ctypes.c_void_p)
        self.user.DestroyIcon.assert_not_called()
        release()
        release()
        self.assertEqual(self.handles, {0: 123, 1: 456})
        self.assertEqual([x.args[0] for x in self.user.DestroyIcon.call_args_list], list(self.icons))

    def test_mismatched_or_recycled_windows_never_receive_messages(self):
        self.pid += 1
        self.assertIsNone(self.apply())
        self.user.SendMessageW.assert_not_called()
        self.pid = os.getpid()
        release = self.apply()
        self.user.SendMessageW.reset_mock()
        self.pid += 1
        release()
        self.user.SendMessageW.assert_not_called()
        self.assertEqual(self.user.DestroyIcon.call_count, 2)

    def test_creation_failure_keeps_tk_icons_and_frees_only_our_handle(self):
        self.user.CreateIconFromResourceEx.side_effect = [self.icons[0], None]
        self.assertIsNone(self.apply())
        self.user.SendMessageW.assert_not_called()
        self.user.DestroyIcon.assert_called_once_with(self.icons[0])

    def test_startup_identifies_before_tk_and_releases_icons_after_event_loop(self):
        import skyuse_studio
        order = []
        tk = Mock()
        tk.Tk.side_effect = lambda: order.append("tk") or self.root
        self.root.deiconify.side_effect = lambda: order.append("show")
        self.root.mainloop.side_effect = lambda: order.append("loop")

        def bind(window):
            self.assertIs(window, self.root)
            order.append("icons")
            return lambda: order.append("released")

        with (patch.object(sys, "platform", "win32"), patch.object(shortcut.ctypes, "windll", create=True),
              patch.object(skyuse_studio, "load_language"), patch.object(skyuse_studio, "tk", tk),
              patch.object(skyuse_studio, "Studio"), patch.object(shortcut, "set_windows_icons", bind),
              patch.object(shortcut, "identify_windows_process", side_effect=lambda: order.append("id"))):
            self.assertEqual(skyuse_studio.main([]), 0)
        self.assertEqual(order, ["id", "tk", "show", "icons", "loop", "released"])

    @unittest.skipUnless(sys.platform == "win32", "Native Windows icon resources")
    def test_windows_accepts_icon_bytes_without_creating_a_window(self):
        user = shortcut.ctypes.WinDLL("user32.dll", winmode=0x800)
        user.DestroyIcon.argtypes = [shortcut.ctypes.c_void_p]
        user.DestroyIcon.restype = shortcut.ctypes.c_int
        for size in (16, 24, 32, 48, 64, 96):
            handle = shortcut._window_icon(user, size)
            self.assertTrue(handle)
            self.assertTrue(user.DestroyIcon(handle))


if __name__ == "__main__":
    unittest.main()
