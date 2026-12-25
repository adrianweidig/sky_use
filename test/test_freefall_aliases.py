"""Freefall launcher routing only. No Cargo, child processes, network or devices."""
import io
from contextlib import redirect_stderr
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_companion as companion
import skyuse_native_client as native

URL = "ws://127.0.0.1:8765/v1/session"
OTHER = "ws://127.0.0.1:18765/v1/session"


class FreefallAliases(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.exe = self.home / "companion/native/freefall-test"
        cfg = {"venv": "a" * 16}
        self.python = companion.python_path(self.home, cfg)
        self.enterContext(patch.object(companion, "ready", return_value=cfg))
        self.binary = self.enterContext(patch.object(native, "_binary", return_value=self.exe))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected child")))
        self.launch = self.enterContext(patch.object(subprocess, "call", return_value=3))
        self.enterContext(redirect_stderr(io.StringIO()))

    def route(self, platform, args, expected):
        self.launch.reset_mock()
        with patch.object(sys, "platform", platform):
            self.assertEqual(companion.command(self.home, "freefall", args), 3)
        # Preserve the client's refusal. Never reinterpret it as a reason to start a brain.
        self.launch.assert_called_once_with(expected)

    def cli(self, *args):
        return [self.python, *companion.FLAGS, "-m", "freefall", *args]

    def test_upstream_two_terminal_example_and_custom_port(self):
        flags = ["--provider", "fake:demo", "--decider", "local"]
        for system in ("linux", "win32"):
            self.route(system, ["brain", *flags], self.cli("serve", "--host", "127.0.0.1", *flags))
            self.route(system, ["client", "--fake", "--mode", "dry-run", "--text", "hi"],
                       [str(self.exe), "--brain", URL, "--text", "hi", "--mode", "dry-run", "--fake"])
            self.route(system, ["client"], [str(self.exe), "--brain", URL])
            self.route(system, ["client", "--brain", OTHER, "--text=--brain"],
                       [str(self.exe), "--brain", OTHER, "--text", "--brain"])
            self.route(system, ["--text", "test", "--brain=" + OTHER],
                       [str(self.exe), "--brain", OTHER, "--text", "test"])

    def test_direct_flags_and_bare_launch_stay_private(self):
        private = [str(self.python), *companion.FLAGS, str(Path(native.__file__).resolve()), str(self.exe)]
        for system in ("linux", "win32"):
            for args in ([], ["--text=hello"], ["--private", "Example", "--mode", "background", "--text", "test"],
                         ["--fake", "--text", "hi"], ["--seconds", "8", "--text", "stop"]):
                self.route(system, args, [*private, *args])
        self.route("linux", ["stop"], [str(self.exe), "stop"])
        self.route("linux", ["--max-width", "640"], [*private, "--max-width", "640"])

    def test_python_commands_and_macos_are_unchanged(self):
        for system in ("linux", "win32", "darwin"):
            for args in (["--help"], ["--version"], ["-h"], ["serve", "--port", "9876"],
                         ["run", "--text", "client"], ["mcp"], ["doctor"], ["models"]):
                self.route(system, args, self.cli(*args))
        self.route("darwin", [], self.cli())
        self.route("darwin", ["--text", "hi"], self.cli("--text", "hi"))
        self.binary.assert_not_called()

    def test_invalid_hosts_and_unsupported_client_options_do_not_start_anything(self):
        with patch.object(sys, "platform", "linux"):
            for flags in (["--host", "0.0.0.0"], ["--host=::"], ["--host", "127.0.0.1", "--host=other"]):
                with self.assertRaisesRegex(ValueError, "127.0.0.1"):
                    companion.command(self.home, "freefall", ["brain", *flags])
            for args in (["client", "--brain", "ws://example.invalid:8765/v1/session"],
                         ["--brain", "ws://192.0.2.1:8765/v1/session"], ["client", "--provider", "fake"],
                         ["--mode", "drive"], ["--mode", "background"], ["--text", "hi", "--y"]):
                self.assertEqual(companion.command(self.home, "freefall", args), 2)
        self.binary.assert_not_called()
        self.launch.assert_not_called()

    def test_windows_client_cannot_autostart_an_adjacent_msi_runtime(self):
        msi = self.exe.parent.parent / "brain/python/python.exe"
        msi.parent.mkdir(parents=True)
        msi.touch()
        with patch.object(sys, "platform", "win32"):
            self.assertEqual(companion.command(self.home, "freefall", ["client"]), 1)
        self.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
