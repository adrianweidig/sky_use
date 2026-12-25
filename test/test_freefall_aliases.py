"""Freefall launcher routing only. No Cargo, child processes, network or devices."""
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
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

    def test_private_mcp_session_is_a_separate_explicit_command(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        fake = SimpleNamespace(run=Mock(return_value=6))
        argv = ["--private", "Example", "--share-app-with-mcp", "--seconds", "300"]
        self.assertIn("local-mcp", companion.ACTIONS)
        with patch.dict(sys.modules, {"skyuse_local_mcp": fake}):
            self.assertEqual(companion.command(self.home, "local-mcp", argv), 6)
        fake.run.assert_called_once_with(argv, home=self.home, python=self.python,
                                       source=companion.source_dir(self.home))
        self.launch.assert_not_called()
        self.binary.assert_not_called()

    def test_references_stay_on_the_companion_cli(self):
        self.route("linux", ["references", "list"], self.cli("references", "list"))
        self.launch.reset_mock()
        self.assertEqual(companion.command(self.home, "references", ["list"]), 3)
        self.launch.assert_called_once_with(self.cli("references", "list"))
        self.binary.assert_not_called()

    def test_explicit_native_output_options_do_not_change_permissions(self):
        for system in ("linux", "win32"):
            self.route(system, ["--tts", "system", "--brain", URL, "--text", "Demo"],
                       [str(self.exe), "--brain", URL, "--text", "Demo", "--tts", "system"])
            self.route(system, ["--show-data", "--brain", URL, "--text", "Demo"],
                       [str(self.exe), "--brain", URL, "--text", "Demo", "--show-data"])
            with patch.object(sys, "platform", system):
                for args in (["--tts", "external"], ["--tts", "system", "--fake"], ["stop", "--tts", "off"]):
                    with self.assertRaises(SystemExit):
                        native._args(args)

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

    def test_external_driver_needs_a_scoped_explicit_connection(self):
        opts = ["--brain", OTHER, "--private", "Sample"]
        for system in ("linux", "win32"):
            for prefix in ([], ["client"]):
                self.route(system, [*prefix, "--stay", "120", *opts],
                           [str(self.exe), *opts, "--stay", "120"])
            with patch.object(sys, "platform", system):
                for args in (["--private", "Sample"], ["--brain", OTHER], [*opts, "--text", "test"],
                             [*opts, "--seconds", "120"], [*opts, "--show-password-managers"],
                             [*opts, "--mode", "drive"], [*opts, "--private", "a" * 257]):
                    with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                        native._args(["--stay", "120", *args])

    def test_linux_window_title_only_routes_controls_without_pixels(self):
        opts = ["--brain", OTHER, "--private", "Sample", "--window-title", "Test Window", "--stay", "90"]
        self.route("linux", ["--window-title", "Test Window", "--brain", OTHER, "--private", "Sample", "--stay", "90"],
                   [str(self.exe), *opts])
        for system, extra in (("win32", []), ("linux", ["--fake"]), ("linux", ["--mode", "guide"]),
                              ("linux", ["--max-width", "980"])):
            with patch.object(sys, "platform", system), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                native._args([*opts, *extra])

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
