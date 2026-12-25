"""Regression checks for the macOS and Linux companion control path."""
import os
from pathlib import Path
import runpy
import socket
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "vendor/freefall"
# Load the package the same way as brain_ctl.py so relative imports such as
# private_fs work in the installed environment and in a clean source checkout.
with patch.object(sys, "path", [str(ROOT / "src"), *sys.path]):
    from freefall.control_path import socket_path


@unittest.skipUnless(sys.platform in ("darwin", "linux"), "Unix control socket")
class ControlPathTests(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        home = Path(tree.name) / ("ü" * 60)
        home.mkdir()
        self.env = patch.dict(os.environ, HOME=str(home))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.directory = home / ".freefall"

    def test_long_home_socket_is_private_and_reachable_by_the_standalone_client(self):
        path = socket_path(30993)
        self.assertEqual(path.parent.parent, Path("/tmp"))
        self.addCleanup(path.parent.rmdir)
        self.assertLess(len(os.fsencode(path)), 104)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(path.parent.stat().st_uid, os.getuid())
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        with patch.object(sys, "path", list(sys.path)):
            ctl = runpy.run_path(str(ROOT / "app/scripts/brain_ctl.py"))
        with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as client:
            server.settimeout(1)
            client.settimeout(1)
            server.bind(str(path))
            self.addCleanup(path.unlink)
            server.listen()
            client.connect(str(ctl["socket_path"](30993)))
            peer, _ = server.accept()
            peer.close()

    def test_cannot_use_an_insecure_shortcut_or_profile(self):
        folder = socket_path(30993).parent
        self.assertEqual(folder.parent, Path("/tmp"))
        folder.chmod(0o755)
        try:
            with self.assertRaises(PermissionError):
                socket_path(30993)
        finally:
            folder.rmdir()
        folder.symlink_to(self.directory, target_is_directory=True)
        try:
            with self.assertRaises(PermissionError):
                socket_path(30993)
        finally:
            folder.unlink()
        self.directory.chmod(0o777)
        with self.assertRaises(PermissionError):
            socket_path(30993)
