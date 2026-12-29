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

    def test_local_ocr_requires_explicit_scope_and_an_additional_exact_background_label(self):
        opts = ["--private", "Fixture", "--text", "Find Export", "--local-ocr"]
        allowed = [*opts, "--mode", "background", "--ocr-press", "Export"]
        forwarded = native._client_args(native._args(allowed))
        self.assertIn("--local-ocr", forwarded)
        self.assertEqual(forwarded[forwarded.index("--ocr-press") + 1], "Export")
        for bad in (
            ["--ocr-press", "Export"], ["--text", "Find", "--local-ocr"],
            [*opts, "--mode", "background"], [*opts, "--ocr-press", "Export"], [*opts, "--yes"],
            [*opts, "--brain", URL], [*opts, "--fake"], [*opts, "--show-password-managers"],
            [*opts, "--runs-dir", "saved"], [*allowed[:-1], " Export"], [*allowed[:-1], "\u202eExport"],
        ):
            with self.subTest(bad=bad):
                self.assertEqual(self.invoke(*bad), 2)
        with patch.object(native.sys, "platform", "linux"):
            self.assertEqual(self.invoke(*opts), 2)
        self.build.assert_not_called()
        self.start.assert_not_called()

    def test_usage_and_invalid_inputs_never_build_or_act(self):
        self.assertEqual(0, self.invoke("--help"))
        self.assertIn("--text", self.stdout.getvalue())
        for flags in [
            ["--mode", "drive"], ["--mode", "background"], ["--max-width", "640"], ["stop"],
            ["--pipewire"], ["--text", " "], ["--private", " "], ["build", "--yes"],
            ["--seconds", "-1"], ["--seconds", str(2**64)], ["--fake", "--provider", "fake:demo"],
            ["--seconds", "0", "--text", "demo"], ["--expect-provider", "fake:demo"],
            ["--brain", URL, "--expect-provider", ""], ["--brain", URL, "--expect-provider", "http://host"],
            ["--brain", URL, "--expect-provider", "demo\nspec"], ["--brain", URL, "--expect-provider", "--yes"],
            ["--marks"], ["build", "--marks"], ["--private", "Fixture", "--marks", "--fake"],
            ["--brain", URL, "--private", "Fixture", "--marks"],
            ["--brain", URL, "--config", "config.toml"], ["--y"],
        ]:
            with self.subTest(flags=flags):
                self.assertEqual(2, self.invoke(*flags))
        self.build.assert_not_called()
        self.start.assert_not_called()

    def test_existing_server_selects_the_model_and_only_the_expected_spec_reaches_rust(self):
        self.assertEqual(2, self.invoke("--brain", URL, "--provider", "fake:demo"))
        self.assertIn("--expect-provider", self.stderr.getvalue())
        self.assertNotIn("fake:demo", self.stderr.getvalue())
        self.start.assert_not_called()
        for spec in ("fake:demo", "ollama:example-vision:7b", "vllm:example/model_1.2"):
            with self.subTest(spec=spec):
                args = ["--brain", URL, "--expect-provider", spec, "--text", "fixture", "--fake"]
                self.assertEqual(0, self.invoke(*args))
                self.assertEqual(args, self.start.call_args.args[0][1:])

    def test_extracted_text_needs_an_explicit_display_option(self):
        opts = ["--text", "fixture"]
        self.assertEqual(native._client_args(native._args(opts)), opts)
        shown = opts + ["--show-data"]
        self.assertEqual(native._client_args(native._args(shown)), shown)

    def test_private_marks_configures_the_server_and_keeps_rust_permissions(self):
        args = ["--private", "Fixture", "--marks", "--text", "demo"]
        self.assertEqual(0, self.invoke(*args))
        self.assertEqual(args, self.start.call_args.args[0][7:])
        self.assertEqual(["--text", "demo", "--private", "Fixture"], native._client_args(native._args(args)))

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

    def test_disclosure_receives_no_keys_paths_or_owner_from_environment(self):
        bases = {"ollama": "https://example.invalid:8000/inference", "vllm": "http://[::1]:8100/v1"}
        cfg = SimpleNamespace(provider="ollama:x", decider="structured: vllm:x", stt="off",
                              key_envs={"ollama": ["SYNTHETIC_KEY"]}, base_url=bases.get)
        with patch.dict(os.environ, {
            "SYNTHETIC_KEY": "test", "ECLIPSE_DECISION_API_KEY": "test",
            "FREEFALL_OWNER_TOKEN": "old", "FREEFALL_OWNER_PIPE": "5", "FREEFALL_OLLAMA_BASE_URL": "old",
        }, clear=True):
            env = native._client_env(cfg, URL)
        self.assertNotIn("SYNTHETIC_KEY", env)
        self.assertNotIn("ECLIPSE_DECISION_API_KEY", env)
        self.assertNotIn("FREEFALL_OLLAMA_BASE_URL", env)
        self.assertNotIn("FREEFALL_VLLM_BASE_URL", env)
        self.assertEqual(URL, env["FREEFALL_OWNER_BRAIN"])
        self.assertNotIn("FREEFALL_OWNER_TOKEN", env)
        self.assertNotIn("FREEFALL_OWNER_PIPE", env)

    def test_managed_python_and_private_brain_overrides(self):
        args = ["--text", "demo", "--provider", "fake:demo", "--decider", "local", "--config", "cfg with spaces"]
        self.assertEqual(0, self.invoke(*args))
        cmd = self.start.call_args.args[0]
        self.assertEqual([str(self.launch["python"]), "-I", "-B", "-X", "utf8", str(SCRIPT.resolve())], cmd[:6])
        self.assertEqual(args, cmd[7:])
        self.assertNotIn("--brain", cmd)

    def test_managed_build_id_ignores_only_unshipped_test_json(self):
        digest = native._revision(self.clients)
        fixture = self.clients / "core" / "fixtures" / "sample.json"
        fixture.parent.mkdir(parents=True)
        fixture.write_text("{}", encoding="utf-8")
        self.assertEqual(native._revision(self.clients), digest)
        fixture.with_suffix(".rs").write_text("fn main() {}", encoding="utf-8")
        self.assertNotEqual(native._revision(self.clients), digest)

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


@unittest.skipUnless(importlib.util.find_spec("freefall"), "requires the isolated companion environment")
class NativeOcrConfigTests(unittest.TestCase):
    def test_local_ocr_configuration_refuses_remote_or_secondary_recipients(self):
        from freefall.config import Config

        with patch.object(native.sys, "platform", "win32"):
            opts = native._args(["--private", "Fixture", "--text", "Inspect", "--local-ocr"])
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, {}, clear=True):
            def read(**overrides):
                settings = {"provider": "vllm:example", "decider": "local",
                            "base_urls": {"vllm": "http://127.0.0.1:8123/v1"}, **overrides}
                with patch("freefall.config.load_config", return_value=Config(**settings)):
                    return native._configuration(opts, work)

            cfg = read(log_sessions=True)
            self.assertEqual((cfg.stt, cfg.grounder, cfg.data_dir), ("off", "", work))
            self.assertFalse(cfg.app_notes or cfg.log_sessions)
            for bad in (
                {"base_urls": {"vllm": "https://example.invalid:8443/v1"}}, {"decider": "openai:example"},
                {"provider": "ollama:example-cloud"}, {"confirmations": False}, {"fallback": ["vllm:other"]},
                {"mcp_servers": {"other": {}}}, {"browser_lane": {"tab": "other"}}, {"pointer": "dexter"},
            ):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "requires a local planner"):
                    read(**bad)


class SyntheticPipeTests(unittest.TestCase):
    def test_child_inherits_only_a_private_pipe_and_can_still_read_stdin(self):
        import asyncio

        child = """
import os, sys
pipe = int(os.environ['FREEFALL_OWNER_PIPE'])
if os.name == 'nt':
    import msvcrt
    pipe = msvcrt.open_osfhandle(pipe, os.O_RDONLY | os.O_BINARY)
assert os.read(pipe, 65) == b'a' * 64 + b'\\n'
assert 'FREEFALL_OWNER_TOKEN' not in os.environ
assert sys.stdin.readline() == 'consent fixture\\n'
"""

        async def run():
            env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "SYSTEMDRIVE") if k in os.environ}
            with native._owner_pipe("a" * 64) as (descriptor, kwargs):
                env["FREEFALL_OWNER_PIPE"] = descriptor
                p = await asyncio.create_subprocess_exec(
                    sys.executable, "-I", "-B", "-c", child, stdin=subprocess.PIPE, env=env, **kwargs
                )
            await asyncio.wait_for(p.communicate(b"consent fixture\n"), timeout=10)
            self.assertEqual(p.returncode, 0)

        asyncio.run(run())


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
        self.assertIn("the vLLM server at https://example.invalid:8443 (planner)", output)
        self.assertNotIn("/models", output)
        self.assertIn("no screen sent", output)


if __name__ == "__main__":
    unittest.main()
