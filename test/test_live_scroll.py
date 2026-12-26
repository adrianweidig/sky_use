"""One-use Live scroll continuation with a synthetic window, clock and input."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_companion_live import Fixture, mod, options


class Window(Fixture):
    preview_count = 0
    on_preview = None
    source = "preview"

    def invoke(self, name, **args):
        if name == "skyuse_observe" and args.get("preview"):
            assert args["session"] == self.token and args["region"] == self.region
            self.preview_count += 1
            # The preview carries the state at capture. An interruption can
            # still arrive before the following guarded native run.
            captured = dict(self.state)
            if self.on_preview:
                self.on_preview()
            return dict(stream=captured, preview=dict(
                region=list(self.region), mimeType="image/jpeg", width=180, height=100,
                frame=self.preview_count, anchor=f"{self.preview_count:016x}"))
        result = super().invoke(name, **args)
        if name == "skyuse_run":
            for row in result["steps"]:
                if row["action"] == "wheel":
                    row.update(source=self.source, point=[191, 121])
        return result


class ScrollTests(unittest.IsolatedAsyncioTestCase):
    def start(self, *args):
        self.window, self.events = Window(), []
        opts = options("--apply", "--activate", "--stdio", *args)
        live = self.live = mod.Live(self.window, opts, self.window.target, self.events.append)
        live.token = self.window.invoke("skyuse_start", window=opts.window)["session"]
        live.lease = self.window._input_owner
        live.hud = Mock()
        live.bind(self.window.state)
        return live

    async def ask(self, text):
        self.live.inbox.submit("ask", text)
        await self.live.tick()
        if self.live.job:
            await asyncio.wait([self.live.job])
            self.live.settle()

    async def refused(self, text="noch ein Stück"):
        before = len(self.window.applied)
        with patch.object(mod, "_local_config", side_effect=AssertionError("planner")):
            await self.ask(text)
        self.assertEqual(len(self.window.applied), before)
        self.assertEqual(self.events[-1]["status"], "needs_input")
        self.assertEqual(self.events[-1]["reason"], "no_scroll_context")

    async def test_one_fresh_center_step_then_consumed(self):
        for ticks, more in ((-6, "Noch ein Stück!"), (4, "weiter scrollen"), (-1, "a little more.")):
            with self.subTest(more=more):
                self.start()
                direction = "down" if ticks < 0 else "up"
                await self.ask(f"scroll {direction} {abs(ticks)} steps")
                with patch.object(mod, "_local_config", side_effect=AssertionError("planner")):
                    await self.ask(more)
                self.assertEqual(self.live.status, "applied")
                first, second = self.window.applied
                self.assertEqual([first["ticks"], second["ticks"]], [ticks, -1 if ticks < 0 else 1])
                self.assertEqual((second["action"], second["via"], second["point"]),
                                 ("wheel", "preview", [90, 50]))
                self.assertNotEqual(first["anchor"], second["anchor"])
                await self.refused()
                self.assertEqual(self.window.preview_count, 2)

    async def test_voice_final_is_a_new_request_but_not_a_partial(self):
        live = self.start("--text", "scrolle nach oben")
        await live.tick()
        await asyncio.wait([live.job])
        live.settle()
        self.assertTrue(live.inbox.claim_voice())
        await live.accept("mic", mod.spoken("SkyUse weiter scrollen"))
        await asyncio.wait([live.job])
        live.settle()
        self.assertEqual([step["ticks"] for step in self.window.applied], [3, 1])
        await self.ask("scroll up")
        self.assertTrue(live.inbox.claim_voice())
        await live.accept("mic", "weiter scrollen", draft=Mock())
        self.assertIsNone(live.job)
        self.assertEqual(self.events[-1]["reason"], "no_scroll_context")

    async def test_ambiguous_request_consumes_context_without_planner(self):
        for text in ("a little more?", "weiter scrollen und klicken", "nochmal",
                     "mit Vollzugriff noch ein Stück"):
            with self.subTest(text=text):
                self.start()
                await self.ask("scroll up")
                await self.refused(text)
                await self.refused()
        live = self.start()
        live.opts.provider = "fake:planner"
        live.config = object()
        await self.refused()

    async def test_click_literal_guide_and_unconfirmed_wheel_never_seed(self):
        for command in ('Click "Next"', 'Type "a little more"', 'Show "Next"'):
            with self.subTest(command=command):
                self.start()
                await self.ask("scroll down")
                await self.ask(command)
                await self.refused()
        self.start()
        self.window.source = "ocr"
        await self.ask("scroll down")
        await self.refused()
        self.start().opts.apply = False
        await self.ask("scroll down")
        await self.refused()
        self.assertFalse(self.window.applied)

    async def test_foreground_loss_and_return_even_with_activation_rights(self):
        for pending in (False, True):
            with self.subTest(pending=pending):
                live = self.start()
                await self.ask("scroll down")
                self.window.state["foreground"] = False
                if pending:
                    live.inbox.submit("ask", "noch ein Stück")
                await live.tick()
                self.assertEqual(live.status, "paused")
                self.window.state["foreground"] = True
                await self.refused()
                self.assertEqual([s["action"] for s in self.window.applied], ["wheel"])

    async def test_rebound_session_or_permissions_cannot_inherit_direction(self):
        for field in ("token", "lease", "generation", "region", "activate", "full_access", "provider"):
            with self.subTest(field=field):
                live = self.start()
                await self.ask("scroll down")
                if field == "token":
                    live.token = self.window.token = "new"
                elif field == "lease":
                    live.lease = self.window._input_owner = object()
                elif field == "generation":
                    self.window.state["generation"] += 1
                    live.bind(self.window.state)
                elif field == "region":
                    live.opts.region[0] += 1
                elif field == "activate":
                    live.opts.activate = False
                elif field == "full_access":
                    live.full_access = True
                else:
                    live.opts.provider = "fake:planner"
                await self.refused()

    async def test_expiry_and_conflict_before_native_post(self):
        for when in ("idle", "preview", "busy", "invalid", "resume"):
            with self.subTest(when=when), patch.object(mod.live_scroll, "monotonic", return_value=100) as clock:
                live = self.start()
                await self.ask("scroll up")
                if when == "idle":
                    clock.return_value = 110
                elif when == "preview":
                    self.window.on_preview = lambda: setattr(clock, "return_value", 110)
                elif when == "busy":
                    self.window.on_preview = lambda: live.inbox.submit("ask", "scroll down")
                elif when == "resume":
                    self.window.on_preview = lambda: self.window.state.update(requires_user_resume=True)
                else:
                    live.inbox.submit("invalid")
                    live.inbox.submit("status")
                await self.refused()
                self.assertFalse(live.uncertain)
                self.assertEqual(self.window.preview_count, 1 if when in ("idle", "invalid") else 2)

    async def test_concurrent_inputs_do_not_seed_a_continuation(self):
        for origin in ("mic", "stdio"):
            with self.subTest(origin=origin):
                live = self.start()
                live.inbox.submit("ask", "scroll down")
                if origin == "mic":
                    live.mic = asyncio.get_running_loop().create_future()
                    live.mic.set_result(("scroll up", False))
                else:
                    live.inbox.submit("ask", "scroll up")
                    live.inbox.submit("status")
                await live.tick()
                await asyncio.wait([live.job])
                live.settle()
                await self.refused()
                await self.ask("scroll up")
                await self.ask("a little more")
                self.assertEqual([step["ticks"] for step in self.window.applied], [-3, 3, 1])

    async def test_stop_during_preview_wins(self):
        live = self.start()
        await self.ask("scroll down")
        self.window.on_preview = lambda: live.inbox.stop("manual_stop")
        with self.assertRaisesRegex(mod.Halt, "manual_stop"):
            await self.ask("weiter scrollen")
        self.assertEqual(len(self.window.applied), 1)


if __name__ == "__main__":
    unittest.main()
