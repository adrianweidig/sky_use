"""Portable launcher tests. Everything below the launcher is mocked by default.

Set SKYUSE_NATIVE_TEST_HOME and SKYUSE_NATIVE_TEST_PYTHON to a disposable
SkyUse root and an installed brain Python for the optional Rust loopback checks.
They only run the synthetic backend, or connect without submitting a task.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "skyuse_native_client.py"
SPEC = importlib.util.spec_from_file_location("skyuse_native_client", SCRIPT)
native = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(native)
URL = "ws://127.0.0.1:8765/v1/session"


class NativeLauncherTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(contextlib.ExitStack())
        self.directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.source = self.directory / "fixture"
        self.clients = self.source / "clients"
        self.clients.mkdir(parents=True)
        for file in ("Cargo.toml", "Cargo.lock", "main.rs"):
            (self.clients / file).write_text("test", encoding="utf-8")
        self.launch = dict(home=self.directory / "SkyUse ä", source=self.source, python=self.directory / "brain")
        stack.enter_context(patch.object(native.sys, "platform", "win32"))
        stack.enter_context(patch.dict(os.environ, {"WAYLAND_DISPLAY": ""}))
        stack.enter_context(patch.object(native.shutil, "which", return_value="/tools/cargo"))
        self.build = stack.enter_context(patch.object(native.subprocess, "run", side_effect=self.compile_fixture))
        self.start = stack.enter_context(patch.object(native.subprocess, "call", return_value=0))
        self.stdout = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.stderr = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))

    def compile_fixture(self, cmd, *, cwd, check):
        self.assertEqual(self.clients, cwd)
        self.assertTrue(check)
        self.assertIn("--locked", cmd)
        self.assertIn("--release", cmd)
        package = cmd[cmd.index("--bin") + 1]
        folder = Path(cmd[cmd.index("--target-dir") + 1]) / "release"
        folder.mkdir()
        (folder / (package + (".exe" if package == "freefall-windows" else ""))).write_bytes(b"fixture")

    def invoke(self, *args):
        return native.run(list(args), **self.launch)

    def test_usage_and_invalid_inputs_never_build_or_act(self):
        self.assertEqual(0, self.invoke("--help"))
        self.assertIn("--text", self.stdout.getvalue())
        for flags in [
            ["--mode", "drive"], ["--mode", "background"], ["--max-width", "640"], ["stop"],
            ["--pipewire"], ["--text", " "], ["--private", " "], ["build", "--yes"],
            ["--seconds", "-1"], ["--seconds", str(2**64)], ["--fake", "--provider", "fake:demo"],
            ["--brain", URL, "--config", "config.toml"], ["--y"],
        ]:
            with self.subTest(flags=flags):
                self.assertEqual(2, self.invoke(*flags))
        self.build.assert_not_called()
        self.start.assert_not_called()

    def test_loopback_only_and_no_credentials_or_suffixes(self):
        for url in [
            URL.replace("127.0.0.1", "192.0.2.1"), URL.replace("127.0.0.1", "localhost.example"),
            URL.replace("8765", "65536"), URL.replace("8765", "0"), URL.replace("ws:", "http:"),
            URL.replace("127.", "key@127."), URL + "?token=bad", URL + "/sub", URL + "#extra",
        ]:
            with self.subTest(url=url):
                self.assertEqual(2, self.invoke("--brain", url))
        self.start.assert_not_called()
        for host in ("127.0.0.1", "localhost", "[::1]"):
            url = URL.replace("127.0.0.1", host)
            self.assertEqual(0, self.invoke("--brain", url, "--fake"))
            self.assertEqual(["--brain", url, "--fake"], self.start.call_args.args[0][1:])

    def test_client_flags_do_not_change_permissions(self):
        text = 'sample with "quotes"; --yes --show-password-managers'
        args = ["--text", text, "--private", "Fixture App", "--mode", "background", "--seconds", "8"]
        self.assertEqual(0, self.invoke("--brain", URL, *args))
        cmd = self.start.call_args.args[0]
        self.assertEqual(["--brain", URL, *args], cmd[1:])
        self.assertNotIn("--yes", cmd)
        self.assertNotIn("--show-password-managers", cmd)

    def test_disclosure_uses_toml_overrides_and_omits_keys_and_paths(self):
        bases = {"ollama": "https://example.invalid:8000/inference", "vllm": "http://[::1]:8100/v1"}
        cfg = SimpleNamespace(provider="ollama:x", decider="structured: vllm:x", stt="off",
                              key_envs={"ollama": ["SYNTHETIC_KEY"]}, base_url=bases.get)
        with patch.dict(os.environ, {"SYNTHETIC_KEY": "test", "ECLIPSE_DECISION_API_KEY": "test"}):
            env = native._client_env(cfg, URL, "owner")
        self.assertNotIn("SYNTHETIC_KEY", env)
        self.assertNotIn("ECLIPSE_DECISION_API_KEY", env)
        self.assertEqual("https://example.invalid", env["FREEFALL_OLLAMA_BASE_URL"])
        self.assertEqual("http://[::1]", env["FREEFALL_VLLM_BASE_URL"])
        self.assertEqual(URL, env["FREEFALL_OWNER_BRAIN"])
        self.assertEqual("owner", env["FREEFALL_OWNER_TOKEN"])

    def test_managed_python_and_private_brain_overrides(self):
        args = ["--text", "demo", "--provider", "fake:demo", "--decider", "local", "--config", "cfg with spaces"]
        self.assertEqual(0, self.invoke(*args))
        cmd = self.start.call_args.args[0]
        self.assertEqual([str(self.launch["python"]), "-I", "-B", "-X", "utf8", str(SCRIPT.resolve())], cmd[:6])
        self.assertEqual(args, cmd[7:])
        self.assertNotIn("--brain", cmd)

    def test_reuses_only_current_build_and_rejects_modified_binary(self):
        self.assertEqual(0, self.invoke("build", "--offline"))
        self.assertIn("--offline", self.build.call_args.args[0])
        exe = Path(self.stdout.getvalue().strip())
        self.assertTrue(exe.exists())
        self.assertEqual(0, self.invoke("--fake"))
        self.assertEqual(1, self.build.call_count)
        exe.write_bytes(b"modified")
        self.assertEqual(1, self.invoke("--fake"))
        self.assertEqual(1, self.start.call_count)
        self.assertIn("checksum", self.stderr.getvalue())
        self.assertEqual(0, self.invoke("build", "--offline"))
        self.assertEqual(b"fixture", exe.read_bytes())
        (self.clients / "main.rs").write_text("new revision", encoding="utf-8")
        self.assertEqual(0, self.invoke("--fake"))
        self.assertEqual(3, self.build.call_count)

    def test_failure_does_not_replace_client_or_start_it(self):
        self.assertEqual(0, self.invoke("build"))
        exe = Path(self.stdout.getvalue().strip())
        (self.clients / "Cargo.lock").write_text("changed", encoding="utf-8")
        self.build.side_effect = subprocess.CalledProcessError(101, "cargo")
        self.assertEqual(1, self.invoke("--fake"))
        self.start.assert_not_called()
        self.assertEqual(b"fixture", exe.read_bytes())

    @patch.object(native.sys, "platform", "linux")
    def test_denied_chmod_does_not_publish_a_binary(self):
        create = Path.chmod

        def guarded(path, *args, **kwargs):
            if path.name.startswith("freefall-linux."):
                raise PermissionError("fixture bind mount")
            return create(path, *args, **kwargs)

        with patch.object(Path, "chmod", guarded):
            self.assertEqual(1, self.invoke("build"))
        self.assertIn("native Linux", self.stderr.getvalue())
        self.assertFalse(any((self.launch["home"] / "companion" / "native").iterdir()))
        self.start.assert_not_called()

    @patch.object(native.sys, "platform", "linux")
    def test_linux_portal_build_and_stop(self):
        self.assertEqual(1, self.invoke("stop"))
        self.build.assert_not_called()
        self.assertEqual(0, self.invoke("build", "--offline"))
        self.assertNotIn("--features", self.build.call_args.args[0])
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}):
            self.assertEqual(0, self.invoke("--fake", "--text", "demo"))
            self.assertEqual(1, self.build.call_count)
            self.assertEqual(0, self.invoke("--text", "demo", "--max-width", "640"))
            self.assertIn("pipewire", self.build.call_args.args[0])
        self.assertEqual(0, self.invoke("stop"))
        self.assertEqual(2, self.build.call_count)
        self.assertEqual(["stop"], self.start.call_args.args[0][1:])
        for width in ("319", "7681", "n/a"):
            self.assertEqual(2, self.invoke("--max-width", width))


@unittest.skipUnless(os.getenv("SKYUSE_NATIVE_TEST_HOME") and os.getenv("SKYUSE_NATIVE_TEST_PYTHON"),
                     "requires the isolated native build and brain environment")
class NativeLoopbackTests(unittest.TestCase):
    def check_run(self, args, *, config=None):
        home = Path(os.environ["SKYUSE_NATIVE_TEST_HOME"]).absolute()
        python = Path(os.environ["SKYUSE_NATIVE_TEST_PYTHON"]).absolute()
        command = (
            "from pathlib import Path; import sys; "
            "sys.path.insert(0,sys.argv[1]); from skyuse_native_client import run; "
            "raise SystemExit(run(sys.argv[4:], python=Path(sys.executable), home=Path(sys.argv[2]), "
            "source=Path(sys.argv[3])))"
        )
        with tempfile.TemporaryDirectory() as work:
            if config:
                Path(work, "test.toml").write_text(config, encoding="utf-8")
                args = [*args, "--config", "test.toml"]
            env = {k: os.environ[k] for k in ("PATH", "SystemDrive", "SystemRoot", "COMSPEC", "PATHEXT",
                                               "TEMP", "TMP", "CARGO_HOME", "RUSTUP_HOME") if k in os.environ}
            env.update(HOME=work, USERPROFILE=work, APPDATA=work, LOCALAPPDATA=work)
            result = subprocess.run(
                [str(python), "-I", "-B", "-X", "utf8", "-c", command, str(SCRIPT.parent), str(home),
                 str(ROOT / "vendor" / "freefall"), "--offline", *args],
                cwd=work, env=env, encoding="utf-8", capture_output=True, timeout=300,
            )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("brain verified", result.stdout)
        if not config:
            self.assertIn("hosted services: none", result.stdout)
        return result.stdout

    def test_scripted_synthetic_input(self):
        output = self.check_run(["--fake", "--text", "demonstrate a dry run"])
        self.assertGreaterEqual(output.count("ok=true"), 4)
        self.assertIn("dry run", output)

    def test_no_task_is_a_connection_check(self):
        output = self.check_run(["--provider", "fake:demo", "--decider", "local"])
        self.assertIn("no screen sent", output)

    def test_recipient_name_from_config_without_submission(self):
        output = self.check_run(
            ["--provider", "vllm:example", "--decider", "local"],
            config='[base_urls]\nvllm = "https://example.invalid:8443/models"\n',
        )
        self.assertIn("the vLLM server at example.invalid (planner)", output)
        self.assertNotIn("/models", output)
        self.assertIn("no screen sent", output)


if __name__ == "__main__":
    unittest.main()
