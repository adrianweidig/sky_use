"""Private MCP lifecycle tests with a synthetic peer. Never access a real app or executable."""
import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skyuse_local_mcp as local

SHARE = ["--private", "Example.exe", "--share-app-with-mcp"]


def fixture_args(*extra):
    with patch.object(sys, "platform", "win32"):
        return local._args([*SHARE, *extra])


class LocalMCPTests(unittest.IsolatedAsyncioTestCase):
    def test_explicit_scope_and_time(self):
        self.assertEqual(fixture_args().seconds, 120)
        self.assertFalse(fixture_args().allow_background)
        a = fixture_args("--allow-background", "--seconds", "86400")
        self.assertEqual((a.allow_background, a.seconds), (True, 86400))
        with patch.object(sys, "platform", "win32"), redirect_stderr(io.StringIO()):
            for bad in (SHARE[:2], SHARE[2:], [*SHARE, "--yes"], [*SHARE, "--drive"],
                        [*SHARE, "--seconds", "0"], [*SHARE, "--provider", "example:model"],
                        [*SHARE, "--brain", "ws://localhost:9000/v1/session"],
                        [*SHARE, "--private", "../other"], [*SHARE, "--private", "a\\b"],
                        [*SHARE, "--private", "a\nb"], [*SHARE, "--private", " "],
                        [*SHARE, "--seconds", "2147483648"]):
                with self.subTest(bad=bad), self.assertRaises(SystemExit):
                    local._args(bad)
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                local._args(SHARE)

    def test_outer_invocation_has_no_ambient_brain_or_shell(self):
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {}, clear=True):
            with patch.object(subprocess, "call", return_value=8) as start:
                self.assertEqual(local.run(SHARE, python=Path("test python"),
                                           home=Path("test home"), source=Path("test source")), 8)
            self.assertEqual(start.call_args.args[0][:5], ["test python", "-I", "-B", "-X", "utf8"])
            self.assertEqual(start.call_args.args[0][-3:], SHARE)
            self.assertNotIn("shell", start.call_args.kwargs)

    async def test_no_build_install_or_repair_even_with_stale_receipt(self):
        with tempfile.TemporaryDirectory() as work, patch.object(subprocess, "run") as run:
            home = Path(work)
            src = home / "src"
            (src / "clients").mkdir(parents=True)
            for name in ("Cargo.lock", "Cargo.toml"):
                (src / "clients" / name).write_bytes(b"fixture")
            app = local.PrivateApp(fixture_args(), home, src)
            with self.assertRaisesRegex(ValueError, "native build"):
                await app.call("observe")
            self.assertFalse((home / "companion").exists())
            place = home / "companion" / "native"
            place.mkdir(parents=True)
            package = "freefall-windows" if sys.platform == "win32" else "freefall-linux"
            exe = place / (package + (".exe" if sys.platform == "win32" else ""))
            exe.write_bytes(b"fixture")
            revision = local.native._revision(src / "clients")
            digest = hashlib.sha256(b"fixture").hexdigest()
            (place / f"{package}.sha256").write_text(f"{revision} plain {digest}", encoding="ascii")
            self.assertEqual(app._executable(), exe)
            exe.write_bytes(b"changed")
            with self.assertRaisesRegex(RuntimeError, "checksum changed"):
                app._executable()
            run.assert_not_called()

    async def test_spawn_uses_owner_pipe_and_excludes_secrets(self):
        app = local.PrivateApp(fixture_args("--allow-background", "--seconds", "540"), ".", ".")
        token = "b" * 64
        with patch.dict(os.environ, {"FAKE_API_KEY": "fixture secret", "FREEFALL_OWNER_TOKEN": "unrelated",
                                     "FREEFALL_BASE_URL": "https://example.invalid"}, clear=True):
            with patch.object(asyncio, "create_subprocess_exec", AsyncMock()) as spawn:
                await app._spawn(Path("fixture"), "ws://127.0.0.1:50001/v1/session", token, "scratch")
        args, kw = spawn.call_args
        self.assertEqual(args[-5:], ("--mode", "background", "--stay", "540", "--share-app-with-mcp"))
        self.assertFalse({"--yes", "--fake", "--text", "--tts"} & set(args))
        self.assertNotIn(token, repr(spawn.call_args))
        self.assertNotIn("fixture secret", repr(spawn.call_args))
        self.assertNotIn("FREEFALL_OWNER_TOKEN", kw["env"])
        self.assertNotIn("FREEFALL_BASE_URL", kw["env"])
        self.assertIn("FREEFALL_OWNER_PIPE", kw["env"])
        self.assertEqual(kw["env"]["HOME"], "scratch")
        for stream in ("stdin", "stdout", "stderr"):
            self.assertEqual(kw[stream], subprocess.DEVNULL)

    async def test_stop_without_observing_cannot_start(self):
        app = local.PrivateApp(fixture_args(), ".", ".")
        with patch.object(app, "_spawn", AsyncMock()) as spawn:
            for op in ("act", "run_task", "set_mode", "approve"):
                with self.assertRaises(ValueError):
                    await app.call(op)
            self.assertEqual(await app.call("stop"), {"stopped": True})
            with self.assertRaises(ValueError):
                await app.call("observe")
            spawn.assert_not_awaited()

    async def test_termination_fallback_uses_own_handle(self):
        child = SimpleNamespace(returncode=None, terminate=Mock(), kill=Mock(),
                                wait=AsyncMock(side_effect=[TimeoutError(), TimeoutError(), 1]))
        await local._reap(child)
        child.terminate.assert_called_once_with()
        child.kill.assert_called_once_with()
        self.assertEqual(child.wait.await_count, 3)

    async def test_stop_on_changed_or_ambiguous_binding(self):
        for attr, bad in (("owner", False), ("private_capture", False), ("mode", "drive"),
                          ("target_app", "other"), ("confirmations", False), ("display_all", True),
                          ("guard_tripped", lambda: True), ("other", True)):
            with self.subTest(attr=attr):
                app = local.PrivateApp(fixture_args(), ".", ".")
                session = app.session = Mock(owner=True, private_capture=True, mode="dry-run",
                                             target_app="Example.exe", confirmations=True, display_all=False,
                                             guard_tripped=lambda: False)
                app.hub = SimpleNamespace(sessions={session})
                app.child = SimpleNamespace(returncode=None)
                app.deadline = asyncio.get_running_loop().time() + 60
                self.assertIs(app._active(), session)
                if attr == "other":
                    app.hub.sessions.add(Mock())
                else:
                    setattr(session, attr, bad)
                with self.assertRaises(ValueError):
                    app._active()
                self.assertTrue(app.stopping.is_set())


class FixtureClient:
    """Synthetic local WebSocket peer, only a generated single-colour JPEG and no inputs."""
    returncode = None

    def __init__(self, app):
        self.app = app
        self.events = []
        self.simulated = []
        self.terminate = self.kill = Mock(side_effect=AssertionError("expected clean WebSocket shutdown"))

    async def spawn(self, exe, url, token, scratch):
        self.path = Path(scratch)
        self.task = asyncio.create_task(self.exchange(url, token))
        return self

    async def exchange(self, url, token):
        from PIL import Image
        from websockets.asyncio.client import connect
        from freefall.server import OWNER_APP_ROLE, OWNER_BRAIN_ROLE, owner_proof
        from freefall.server.session import HEADER
        try:
            assert url.startswith("ws://127.0.0.1:")
            async with connect(url, proxy=None) as ws:
                nonce = "1" * 32
                create = dict(mode=self.app.mode, modes=[self.app.mode], target_app="Example.exe",
                              capture="app", owner_nonce=nonce, owner_proof=owner_proof(token, OWNER_APP_ROLE, nonce))
                await ws.send(json.dumps(dict(type="session.create", data=create)))
                event = json.loads(await ws.recv())
                assert event["type"] == "session.created"
                assert event["data"]["owner_proof"] == owner_proof(token, OWNER_BRAIN_ROLE, nonce)
                image = io.BytesIO()
                Image.new("RGB", (192, 112), "navy").save(image, "JPEG")
                self.pixels = image.getvalue()
                await ws.send(HEADER.pack(1, 0.1, 1) + self.pixels)
                async for msg in ws:
                    event = json.loads(msg)
                    self.events.append(event["type"])
                    if event["type"] == "computer.commands":
                        commands = event["data"]["cmds"]
                        assert all(cmd["mode"] == "dry-run" for cmd in commands)
                        self.simulated.extend(commands)
                        results = [dict(cmd_id=c["cmd_id"], at=0.2, ok=True) for c in commands]
                        await ws.send(json.dumps(dict(type="computer.command.results", data=dict(results=results))))
        finally:
            self.returncode = 0

    async def wait(self):
        await self.task
        return self.returncode


@unittest.skipUnless(importlib.util.find_spec("freefall") and importlib.util.find_spec("mcp"),
                     "requires the companion dependencies")
class PrivateLoopbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = local.PrivateApp(fixture_args("--seconds", "3600"), ".", ".")
        self.client = FixtureClient(self.app)
        self.app._executable = Mock(return_value=Path("not-a-real-executable"))
        self.app._spawn = self.client.spawn
        self.addAsyncCleanup(self.app.close)

    async def test_stdio_tools_observe_only_on_request_and_close(self):
        mcp = local.build(self.app)
        self.assertEqual({t.name for t in await mcp.list_tools()},
                         {"freefall_observe", "freefall_act", "freefall_stop"})
        self.app._executable.assert_not_called()
        result = await mcp.call_tool("freefall_observe", {})
        self.assertEqual(json.loads(result[0].text), {"seq": 1, "mode": "dry-run", "elements": []})
        self.assertEqual(base64.b64decode(result[1].data), self.client.pixels)
        self.assertTrue(self.app.session.owner and self.app.session.private_capture)
        self.assertFalse(self.app.session.cfg.log_sessions or self.app.session.cfg.drive_allowed)
        self.assertTrue(self.app.session.cfg.confirmations)
        self.assertGreater(self.app.deadline - asyncio.get_running_loop().time(), 3500)
        await mcp.call_tool("freefall_stop", {})
        self.assertEqual(self.client.returncode, 0)
        self.assertFalse(self.client.path.exists())
        with self.assertRaises(ValueError):
            await self.app.call("observe")
        self.app._executable.assert_called_once()

    async def test_observed_area_resolves_only_the_matching_button(self):
        from freefall.elements import ElementTable
        self.app.window_pin = "123.456.789"
        await self.app.call("observe")
        controls = {n: dict(role="button", title="Option", x=x, y=12, w=60, h=20)
                    for n, x in [(1, 8), (2, 94)]}
        tree = ElementTable("t1", 1, 192, 112, controls)
        self.app.session.elements.put(tree)
        reply = await self.app.call("observe")
        self.assertTrue(reply["controls_current"])
        with self.assertRaisesRegex(ValueError, "target_changed"):
            await self.app.call("act", lines=["press #1"], observed_table=tree, observed_box=(94, 12, 60, 20))
        self.assertEqual(self.client.simulated, [])
        await self.app.call("observe")
        await self.app.call("act", lines=["press #2"], observed_table=tree, observed_box=(94, 12, 60, 20))
        self.assertEqual([cmd["line"] for cmd in self.client.simulated], ["press #2"])

    async def test_ambiguous_request_stops_before_any_press(self):
        from freefall.elements import ElementTable
        self.app.window_pin = "123.456.789"
        await self.app.call("observe")
        controls = {n: dict(role="button", title=label, x=x, y=12, w=46, h=20)
                    for n, x, label in [(1, 8, "Option"), (2, 66, "Option"), (3, 124, "Next")]}
        tree = ElementTable("t1", 1, 192, 112, controls)
        self.app.session.elements.put(tree)
        await self.app.call("observe")
        with self.assertRaisesRegex(ValueError, "target_changed"):
            await self.app.call("act", lines=["press #1", "press #3"], observed_table=tree)
        await self.app.call("observe")
        with self.assertRaisesRegex(ValueError, "clarification_required"):
            await self.app.call("act", lines=["press #1"], observed_table=tree)
        self.assertFalse(any(c["line"].startswith("press ") for c in self.client.simulated))

    async def test_pinned_observation_does_not_export_pixels_or_prompt_text(self):
        self.app.window_pin = "123.456.789"
        result = await self.app.call("observe")
        self.assertEqual(result, dict(seq=1, mode="dry-run", controls_current=False))
        with self.assertRaises(ValueError):
            await self.app.call("act", lines=["press #1"])
        self.assertNotIn("computer.commands", self.client.events)

    async def test_background_is_separate_and_no_self_approval(self):
        app = self.app
        app.options.allow_background = True
        app.mode = "background"
        observation = await app.call("observe")
        self.assertEqual(observation["mode"], "background")
        self.assertFalse(app.session.cfg.dry_run)
        self.assertFalse(app.session.cfg.drive_allowed)
        self.assertTrue(app.session.confirmations)
        with self.assertRaises(ValueError):
            await app.call("approve")
        await app.close()
        self.assertNotIn("computer.commands", self.client.events)

    async def test_observe_required_between_batches_and_no_session_click_ceiling(self):
        app = self.app
        with self.assertRaisesRegex(ValueError, "Observe"):
            await app.call("act", lines=["click 60 60"])
        await app.call("observe")
        self.assertNotIn("no acknowledgement", str(await app.call("act", lines=["click 60 60"])).lower())
        self.assertEqual(self.client.simulated[0]["line"], "click 60 60")
        with self.assertRaisesRegex(ValueError, "Observe"):
            await app.call("act", lines=["click 60 60"])
        real_call = app.session.call
        async def mock_call(op, **kwargs):
            if op == "act":
                return ["synthetic"]
            return await real_call(op, **kwargs)
        with patch.object(app.session, "call", mock_call):
            for _ in range(25):
                await app.call("observe")
                self.assertEqual(await app.call("act", lines=["click 60 60"]), ["synthetic"])
        self.assertEqual(len(self.client.simulated), 1)

    async def test_expiry_and_disconnect_are_terminal(self):
        await self.app.call("observe")
        self.app.deadline = 0
        await asyncio.wait_for(self.app.lifecycle, 2)
        self.assertTrue(self.app.stopping.is_set())
        self.assertEqual(self.client.returncode, 0)
        with self.assertRaises(ValueError):
            await self.app.call("act", lines=["click 60 60"])

    async def test_client_disconnect_does_not_restart_or_use_another_session(self):
        await self.app.call("observe")
        await self.app.session.ws.close()
        await asyncio.wait_for(self.app.lifecycle, 2)
        with self.assertRaises(ValueError):
            await self.app.call("observe")
        self.app._executable.assert_called_once()

    async def test_stop_interrupts_in_flight_request(self):
        await self.app.call("observe")
        real_call = self.app.session.call
        waiting = asyncio.Event()
        ended = asyncio.Event()
        async def delayed(op, **kwargs):
            if op == "act":
                waiting.set()
                await ended.wait()
                return ["late"]
            if op == "stop":
                ended.set()
            return await real_call(op, **kwargs)
        with patch.object(self.app.session, "call", delayed):
            action = asyncio.create_task(self.app.call("act", lines=["click 60 60"]))
            await asyncio.wait_for(waiting.wait(), 2)
            with self.assertRaisesRegex(ValueError, "in progress"):
                await self.app.call("observe")
            await asyncio.wait_for(self.app.call("stop"), 2)
            with self.assertRaises(ValueError):
                await action


if __name__ == "__main__":
    unittest.main()
