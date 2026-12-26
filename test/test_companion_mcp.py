"""SkyUse + Freefall. No real app, credentials, capture, input, server port or model.

Run with the companion interpreter to include the stdio and cross-process test.
Only the fake app's input sink and SkyUse's physical desktop are replaced there.
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import skyuse_companion as companion
import skyuse_freefall_mcp as wrapper
from skydive_pipeline import ownership


def fixture_server():
    """Run the actual MCP tools with a synthetic frame and a recording app."""
    import asyncio
    from io import BytesIO

    sys.path.insert(0, str(ROOT / "vendor/freefall/src"))
    from PIL import Image
    from freefall.config import Config
    from freefall.mcp import build
    from freefall.server import Session
    from freefall.server.dispatch import ExecResult, WireSink
    from freefall.types import Frame

    home = Path.home()
    assert home == Path.cwd() and (home / "companion/current.json").is_file()
    app = Session(Config(provider="fake:demo", decider="fake", stt="off",
                         log_sessions=False, data_dir=str(home)), ws=AsyncMock())
    app.mode = "background"
    app.modes.add(app.mode)
    jpeg = BytesIO()
    Image.new("RGB", (32, 24), "navy").save(jpeg, format="JPEG")
    app.ring.push(Frame(jpeg.getvalue(), 32, 24, app.clock.now()))

    async def record(sink, command, frame):
        with (home / "events").open("a", encoding="utf-8") as log:
            log.write(command.raw + "\n")
        async with asyncio.timeout(12):
            while (home / "pause").exists():
                await asyncio.sleep(.01)
        sink.s.sent_cmd_id = sink.s.cmd_id
        return ExecResult(command)

    with patch.object(WireSink, "execute", record):
        build(bridge=app).run()


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        env = {k: os.environ[k] for k in ("PATH", "SystemDrive", "SystemRoot", "COMSPEC", "PATHEXT")
               if k in os.environ}
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR"):
            env[key] = str(self.home)
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.assertEqual(self.home, Path.home())
        self.client = wrapper.Client(self.home)
        self.addCleanup(self.client.close)
        src = companion.source_dir(self.home)
        src.mkdir(parents=True)
        (src / "pyproject.toml").write_text('[project]' + "\n" + 'version = "1"', encoding="utf-8")
        (src / "skyuse-runtime.json").write_bytes(b"{}")
        self.tools = [{"name": name, "inputSchema": {"type": "object"}} for name in sorted(wrapper.NAMES)]
        self.cfg = dict(format=1, enabled=True, venv="a" * 16,
                        snapshot=hashlib.sha256(b"{}").hexdigest(), tools=self.tools)
        self.exe = companion.python_path(self.home, self.cfg)
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()  # Registration check only. The test substitutes its own Python.
        self.scripts = self.home / "scripts"
        self.scripts.mkdir()
        # A core-only installation deliberately omits the optional bridge.
        for name in ("skytools.py", "skyuse_companion.py", "skyuse_freefall_mcp.py"):
            shutil.copyfile(SCRIPTS / name, self.scripts / name)

    def register(self, **overrides):
        companion.manifest(self.home).write_text(json.dumps({**self.cfg, **overrides}), encoding="utf-8")

    def discover(self):
        spec = importlib.util.spec_from_file_location("_test_skytools", self.scripts / "skytools.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_registration_is_lazy_and_all_or_nothing(self):
        with patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected child")):
            self.assertFalse(self.discover().COMPANION_NAMES)
            self.register(enabled=False)
            self.assertEqual([], wrapper.advertised(self.home))
            self.assertFalse(self.discover().COMPANION_NAMES)
            self.register(tools=self.tools[:-1] + [self.tools[0]])
            self.assertFalse(self.discover().COMPANION_NAMES)
            with self.assertRaises(ValueError):
                wrapper.advertised(self.home)
            self.register()
            self.assertEqual(self.tools, wrapper.advertised(self.home))
            schema = self.discover().reply({"method": "tools/list"})["tools"]
            names = [entry["name"] for entry in schema]
            self.assertIn("skyuse_start", names)
            self.assertEqual(sorted(wrapper.NAMES), sorted(n for n in names if n.startswith("freefall_")))
            with self.assertRaises(ValueError):
                self.client.call("skyuse_run", {})

    def test_uncertain_input_is_never_replayed_or_redirected(self):
        self.register()
        self.client.proc = Mock()
        self.client.proc.poll.return_value = None
        self.client.binding = (self.cfg["snapshot"], self.cfg["venv"])
        with patch.object(self.client, "_open") as start, \
                patch.object(self.client, "_rpc", side_effect=queue.Empty) as rpc:
            with self.assertRaisesRegex(RuntimeError, "No request was repeated"):
                self.client.call("freefall_act", {"lines": ["move 5 6"]})
            rpc.assert_called_once()
            self.assertIsNone(self.client.proc)
            self.client.proc = Mock()
            self.client.binding = ("changed", self.cfg["venv"])
            with self.assertRaises(RuntimeError):
                self.client.call("freefall_act", {"lines": ["move 5 6"]})
            rpc.assert_called_once()
            start.assert_not_called()

    def test_media_only_on_successful_observe(self):
        self.register()
        for name, failed, mime in [("freefall_act", False, "image/jpeg"),
                                   ("freefall_observe", True, "image/jpeg"),
                                   ("freefall_observe", False, "image/png")]:
            result = dict(isError=failed, content=[dict(type="image", mimeType=mime, data="AA==")])
            with self.subTest(name=name, failed=failed, mime=mime), \
                    patch.object(self.client, "_open"), patch.object(self.client, "_rpc", return_value=result):
                with self.assertRaises(RuntimeError):
                    self.client.call(name, {})

    def test_guard_optional_only_without_a_registration(self):
        self.assertIsNone(ownership.reserve(self.home))
        self.register()
        with self.assertRaisesRegex(RuntimeError, "Missing Freefall input guard"):
            ownership.reserve(self.home)

    @unittest.skipUnless(importlib.util.find_spec("mcp") and importlib.util.find_spec("pydantic_settings"),
                         "Run with the SkyUse companion interpreter")
    def test_stdio_sessions_mutually_exclude_input_until_release(self):
        from skyportable import Desktop

        self.register()
        host = self.discover()
        popen = subprocess.Popen
        events, pause = self.home / "events", self.home / "pause"

        def fixture(cmd, **kwargs):
            self.assertEqual([str(self.exe), *companion.FLAGS, "-m", "freefall", "mcp"], cmd)
            return popen([sys.executable, *companion.FLAGS, str(Path(__file__).resolve()), "--fixture"], **kwargs)

        def call(name, **args):
            return host.reply({"method": "tools/call", "params": {"name": name, "arguments": args}})

        def desktop():
            d = Desktop()
            d.driver = Mock(read_only=False, input=True)
            d.attach = Mock()
            d.stats = Mock(return_value={})
            return d

        with patch.object(wrapper, "CLIENT", self.client), patch.object(subprocess, "Popen", side_effect=fixture) as started, \
                patch("skyportable.lease", return_value=None), patch.object(wrapper, "TIMEOUT", 20):
            with desktop() as classic:
                classic.start("1.2", "Open the neutral panel", activate=True)
                classic.attach.assert_called_once()
                view = call("freefall_observe")
                self.assertFalse(view.get("isError"), view)
                picture = next(block for block in view["content"] if block["type"] == "image")
                self.assertEqual("image/jpeg", picture["mimeType"])
                self.assertTrue(base64.b64decode(picture["data"], validate=True).startswith(b"\xff\xd8"))
                denied = call("freefall_act", lines=["move 5 6"])
                self.assertTrue(denied.get("isError"), denied)
                self.assertIn("acting on this computer", str(denied))
                self.assertFalse(events.exists())
            # Hold Freefall inside its real command batch while SkyUse attempts to activate a window.
            with ThreadPoolExecutor(max_workers=1) as pool:
                pause.touch()
                pending = pool.submit(call, "freefall_act", lines=["move 8 9"])
                try:
                    deadline = time.monotonic() + 8
                    while not events.exists() and not pending.done() and time.monotonic() < deadline:
                        time.sleep(.01)
                    if pending.done():
                        self.fail(str(pending.result()))
                    self.assertTrue(events.exists())
                    with desktop() as second:
                        with self.assertRaisesRegex(ValueError, "acting on this computer"):
                            second.start("1.2", "Open a different neutral panel", activate=True)
                        second.attach.assert_not_called()
                        self.assertIsNone(second.token)
                finally:
                    pause.unlink()
                completed = pending.result(timeout=12)
            self.assertFalse(completed.get("isError"), completed)
            self.assertEqual(["move 8 9"], events.read_text("utf-8").splitlines())
            with desktop() as final:
                final.start("1.2", "Return to the neutral panel", activate=True)
                final.attach.assert_called_once()
            started.assert_called_once()


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        fixture_server()
    else:
        unittest.main()
