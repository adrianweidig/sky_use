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
from unittest.mock import patch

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
        for expected in ("pythonw.exe", args, str(files["icon"]), "SkyUse Studio"):
            self.assertTrue(expected.encode("utf-16le") in raw)
        with Image.open(files["icon"]) as icon:
            self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= icon.ico.sizes())
        self.assertTrue(self.invoke("install")["installed"])
        self.assertEqual(entry.read_bytes(), raw)
        self.assertFalse(self.invoke("remove")["installed"])
        self.assertFalse(entry.exists())
        self.assertFalse(files["icon"].exists())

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


if __name__ == "__main__":
    unittest.main()
