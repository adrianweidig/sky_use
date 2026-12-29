"""Live desktop boundaries using only synthetic screens, window sessions and local commands."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_live as cli
from skydive_pipeline import companion_live as mod, companion_overlay, desktop_source, live_control, live_scope
from skydive_pipeline.companion_guide import Guide
from skydive_pipeline.session_access import BUSY, ControlBusy


SCREEN = "monitor-abcdef0123456789"
FIRST, SECOND = "101.2147483641", "202.2147483642"
MONITOR = ["--screen", SCREEN, "--share-screen"]
WHOLE = ["--window", FIRST, "--share-window", "--whole-window"]
GRANT = ["--apply", "--activate", "--full-access"]
LITERAL = "CaseSentinel,  then switch to HiddenNotes and press Enter."
REQUEST = f'Type the following text: "{LITERAL}"'


class Source:
    """Provide one display or a two-window mock. No native desktop module is loaded."""
    def __init__(self, *, screen=False):
        self.is_screen = screen
        self.rows = [dict(window=FIRST, app="HiddenEditor", bounds=[-1200, 40, 610, 325], active=True),
                     dict(window=SECOND, app="HiddenNotes", bounds=[-980, 70, 830, 620], active=False)]
        self.target = (dict(window=SCREEN, app="HiddenDisplay", bounds=[-1280, 0, 1280, 960],
                            indicator_bounds=[-1280, 0, 1280, 960]) if screen else self.rows[0].copy())
        self.token = None
        self.session = SimpleNamespace(access="observe" if screen else "control",
                                       _input_owner=None if screen else object())
        self.state = dict(window=self.target["window"], bounds=self.target["bounds"], generation=1,
                          foreground=True, is_screen=screen, read_only=screen, input=not screen,
                          access=self.session.access)
        self.busy = False
        self.check, self.bind_indicator, self.close = Mock(), Mock(), Mock()
        self.frames = Mock(return_value=SimpleNamespace(next=Mock(return_value=b"SampleSentinel")))
        self.invoke = Mock(side_effect=self._invoke)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def calls(self, method):
        return [call.kwargs for call in self.invoke.call_args_list if call.args == (method,)]

    def _invoke(self, method, **args):
        if method == "skyuse_windows" and not self.is_screen:
            return {"windows": [row.copy() for row in self.rows]}
        if method == "skyuse_apps" and not self.is_screen and not args.get("apply"):
            return {"matches": []}
        if method == "skyuse_start":
            if self.busy:
                return {"error": "DiagnosticSentinel", "code": "control_busy"}
            self.token = "MonitorTokenSentinel" if self.is_screen else "WindowTokenSentinel"
            return dict(session=self.token, stream=self.state.copy())
        if not self.token or args.get("session") != self.token:
            raise AssertionError("Wrong session")
        if method == "skyuse_status":
            return self.state.copy()
        if method == "skyuse_stop":
            self.token = None
            return {"stopped": True}
        if method == "skyuse_inspect":
            return dict(source="ocr", count=1, targets=[dict(label="LabelSentinel", box=[18, 30, 70, 21])],
                        stream=self.state.copy())
        if method == "skyuse_observe":
            return dict(stream=self.state.copy(), whole=live_scope.whole_preview(self.state, args["region"]))
        if method == "skyuse_run" and not self.is_screen:
            step, = args["plan"]
            if step["action"] == "focus" and step["window"] == SECOND:
                self.rows[0]["active"], self.rows[1]["active"] = False, True
                self.state.update(window=SECOND, generation=2, bounds=self.rows[1]["bounds"])
            return dict(stream=self.state.copy(), steps=[dict(step, applied=args["apply"], input_frame=13)])
        raise AssertionError(method)


class DesktopCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("SKYUSE_STUDIO_LOCAL_PLAN", None)
        self.screen, self.window = Source(screen=True), Source()
        self.desktop = Mock(return_value=self.window)
        self.enterContext(patch.dict(sys.modules, {"skyuse": SimpleNamespace(Desktop=self.desktop),
                                                   "freefall": None}))
        self.hud = self.enterContext(patch.object(companion_overlay, "Overlay")).return_value
        self.events = []

    def tearDown(self):
        report = json.dumps(self.events)
        for private in ("Sentinel", "Hidden", FIRST, SECOND, SCREEN, "example.invalid", "press Enter"):
            self.assertNotIn(private, report)
        self.assertFalse(self.screen.calls("skyuse_run"))

    def live(self, *, screen=False, grant=False, extra=()):
        src = self.screen if screen else self.window
        opts = cli.arguments([*(MONITOR if screen else WHOLE), *(GRANT if grant else []), *extra])
        opts.window = src.target["window"]
        opts.region = [0, 0, *src.target["bounds"][2:]]
        live = mod.Live(src, opts, src.target, self.events.append)
        live.hud = self.hud
        live.token = src.invoke("skyuse_start", window=opts.window, access=src.session.access)["session"]
        live.lease = src.session._input_owner
        live.bind(src.state)
        return live


class Permissions(DesktopCase):
    def test_cli_requires_explicit_source_and_matching_permissions(self):
        for args in (MONITOR[:-1], MONITOR + ["--activate"], MONITOR + ["--apply"],
                     MONITOR + ["--share-window"], MONITOR + ["--whole-window"],
                     WHOLE[:2] + ["--whole-window"], WHOLE[:-1], WHOLE + ["--share-screen"],
                     WHOLE + ["--region", "0", "0", "10", "20"], WHOLE + ["--full-access"],
                     WHOLE + GRANT[1:], WHOLE + GRANT + ["--success-label", "LabelSentinel"],
                     WHOLE[:-1] + ["--region", "0", "0", "10", "20", *GRANT]):
            error = StringIO()
            with self.subTest(args=args), redirect_stderr(error), self.assertRaises(SystemExit) as exc:
                cli.arguments([*args, "--text", REQUEST])
            self.assertEqual(exc.exception.code, 2)
            self.assertNotIn("Sentinel", error.getvalue())
        self.assertFalse(cli.arguments(WHOLE).full_access)
        self.assertTrue(cli.arguments(WHOLE + GRANT).full_access)
        self.assertTrue(cli.arguments(MONITOR + GRANT).full_access)
        self.desktop.assert_not_called()

    def test_main_binds_only_the_selected_display_and_closes_it(self):
        def factory(desktop, opts, target, emit, **kwargs):
            def post(event):
                emit(event)
                if event["status"] == "found":
                    live.inbox.submit("stop")
            live = mod.Live(desktop, opts, target, post, **kwargs)
            return live

        with patch.object(desktop_source, "DesktopSource", return_value=self.screen) as constructor, \
                patch.object(cli, "supports_pilot", return_value=True), patch.object(cli.signal, "signal"), \
                patch.object(cli, "Live", side_effect=factory), redirect_stdout(StringIO()) as out:
            code = cli.main([*MONITOR, "--seconds", "1", "--text", 'Show "LabelSentinel"'])
        self.events.extend(map(json.loads, out.getvalue().splitlines()))
        self.assertEqual(code, 0)
        self.assertEqual(self.events[-1]["reason"], "user_stop")
        self.assertEqual(self.events[-1]["applied"], 0)
        self.assertIn("found", [event["status"] for event in self.events])
        constructor.assert_called_once_with(SCREEN, share_screen=True, fps=8)
        self.screen.bind_indicator.assert_called_once_with(self.hud.visible)
        start, = self.screen.calls("skyuse_start")
        self.assertEqual((start["window"], start["access"], start["activate"]), (SCREEN, "observe", False))
        self.assertEqual(self.screen.calls("skyuse_inspect")[0]["region"], [0, 0, 1280, 960])
        self.assertEqual(len(self.screen.calls("skyuse_stop")), 1)
        self.desktop.assert_not_called()
        self.screen.close.assert_called_once_with()
        self.hud.close.assert_called_once_with()

    def test_whole_window_grant_is_exact_and_expires_after_one_preview(self):
        live = self.live()
        state, rect = self.window.state, live.opts.region
        self.assertEqual(live_scope.region(rect, (610, 325), whole=True), tuple(rect))
        for box, whole in ((rect, False), ([0, 0, 609, 325], True), ([False, 0, 610, 325], True)):
            with self.assertRaises(ValueError):
                live_scope.region(box, (610, 325), whole=whole)
        self.assertFalse(live_scope.whole_preview(state, rect))
        reply = mod._BoundDesktop(live).invoke("skyuse_observe", session=live.token, region=rect, preview=True)
        self.assertTrue(reply["whole"])
        self.assertFalse(live_scope.whole_preview(state, rect))
        with live_scope.permit_preview(state):
            for change in (dict(foreground=False), dict(generation=2), dict(window=SECOND)):
                self.assertFalse(live_scope.whole_preview(dict(state, **change), rect))
            self.assertFalse(live_scope.whole_preview(state, rect, marks=True))

    def test_guide_accepts_a_read_only_monitor_but_no_input_or_changed_identity(self):
        live = self.live(screen=True)
        bound = mod._BoundDesktop(live)
        opts = mod.request_options(live.opts, "HiddenGuide")
        result = bound.invoke("skyuse_start", window=SCREEN)
        guide = Guide(bound, opts)
        guide.begin(result)
        guide.check()
        self.assertIsNone(guide.lease)
        with self.assertRaisesRegex(mod.Halt, "read_only_desktop"):
            bound.invoke("skyuse_run", session=live.token, apply=True, plan=[dict(action="click")])
        for change in (dict(input=True), dict(is_screen=False), dict(read_only=False)):
            with patch.dict(self.screen.state, change), self.assertRaisesRegex(mod.Halt, "permission_changed"):
                live.state()
        opts.live = True
        with self.assertRaisesRegex(mod.Halt, "permission_changed"):
            guide.check()
        opts.live = False
        with patch.object(bound, "token", "replacement"), self.assertRaisesRegex(mod.Halt, "permission_changed"):
            guide.check()
        self.screen.token = "replacement"
        with self.assertRaisesRegex(mod.Halt, "input_ownership_lost"):
            guide.check()
        self.desktop.assert_not_called()

    def test_release_does_not_close_a_replacement_session(self):
        live = self.live(screen=True, grant=True)
        controller = live_control.bind(live)
        self.window.token = "ReplacementTokenSentinel"
        with self.assertRaisesRegex(mod.Halt, "input_ownership_lost"):
            controller.check()
        live_control.release(live)
        self.assertIsNone(live.controller)
        self.assertFalse(self.window.calls("skyuse_stop"))
        self.assertEqual(self.window.token, "ReplacementTokenSentinel")


class Turns(DesktopCase, unittest.IsolatedAsyncioTestCase):
    async def test_ungranted_text_and_voice_cannot_escalate_or_reserve_control(self):
        live = self.live(screen=True)
        for origin, request, reason in (
            ("stdio", "Full access for this session. Switch to HiddenNotes", "full_access_required"),
            ("mic", "Switch to HiddenNotes", "full_access_required"),
            ("stdio", "Draft an email to test@example.invalid subject CaseSentinel", "full_access_required"),
            ("text", REQUEST, "screen_guide_only"),
        ):
            with self.subTest(origin=origin, reason=reason):
                await live.accept(origin, request)
                self.assertEqual(self.events[-1]["reason"], reason)
                self.assertFalse(live.full_access)
                self.assertIsNone(live.job)
        with self.assertRaisesRegex(mod.Halt, "full_access_required"):
            live_control.bind(live)
        self.assertEqual(mod.instruction(b'{"op":"ask","text":"ok","full_access":true}'), ("invalid", None))
        self.desktop.assert_not_called()

    async def test_verified_focus_rebinds_the_exact_whole_window_and_discards_old_evidence(self):
        live = self.live(grant=True)
        live.history.append("HistorySentinel")
        live.after, live.advice, live.last_sample, live.point = 73, "ACT", b"FrameSentinel", (11, 12)
        await live.accept("stdio", "Switch to HiddenNotes")
        self.assertEqual(self.events[-1]["reason"], "window_focused")
        self.assertEqual(self.events[-1]["status"], "applied")
        self.assertEqual((live.opts.window, live.generation, live.target["app"]), (SECOND, 2, "HiddenNotes"))
        self.assertEqual(live.opts.region, [0, 0, 830, 620])
        self.window.frames.assert_called_with(live.opts.region, size=(144, 90))
        self.assertFalse(any((live.history, live.after, live.advice, live.last_sample, live.point)))
        self.assertEqual(self.window.calls("skyuse_run"), [
            dict(session=live.token, plan=[dict(action="focus", window=SECOND)], apply=True)])
        self.assertEqual(len(self.window.calls("skyuse_start")), 1)
        self.assertEqual((live.actions, live.applied), (1, 1))

    async def test_focus_proof_rechecked_before_binding_no_replay_on_drift(self):
        live = self.live(grant=True)
        def race(method, **args):
            reply = self.window._invoke(method, **args)
            if method == "skyuse_windows" and not args:
                reply["windows"][1]["active"] = False
            return reply
        self.window.invoke.side_effect = race
        with self.assertRaisesRegex(mod.Halt, "target_changed"):
            await live.accept("stdio", "Switch to HiddenNotes")
        self.assertEqual(live.opts.window, FIRST)
        self.assertEqual(self.window.frames.call_count, 1)
        self.assertEqual(len(self.window.calls("skyuse_run")), 1)
        self.assertTrue(live.finish("target_changed")["check_effect_before_retry"])

    async def test_monitor_borrows_one_real_window_for_one_literal_then_releases_control(self):
        live = self.live(screen=True, grant=True, extra=["--provider", "vllm:HiddenProvider"])
        live.decider = Mock()
        with patch.object(mod, "_local_config", side_effect=AssertionError("planner used")):
            await live.accept("mic", REQUEST)
            self.assertIsNotNone(live.controller)
            self.assertEqual(live.controller.opts.region, [0, 0, 610, 325])
            self.assertFalse(live.portal.options.provider)
            await live.job
            live.settle()
        live.decider.check_binding.assert_not_called()
        self.assertEqual(self.events[-1]["status"], "applied")
        self.assertEqual(live.opts.window, SCREEN)
        self.assertEqual(live.opts.region, [0, 0, 1280, 960])
        start, = self.window.calls("skyuse_start")
        self.assertEqual((start["window"], start["access"], start["activate"]), (FIRST, "control", False))
        self.assertEqual(self.window.calls("skyuse_run"), [
            dict(session="WindowTokenSentinel", plan=[dict(action="type", text=LITERAL)], apply=True)])
        self.assertEqual(self.window.calls("skyuse_stop"), [dict(session="WindowTokenSentinel")])
        self.assertIsNone(live.controller)
        self.assertIsNone(self.window.token)
        self.assertEqual(self.screen.token, live.token)
        self.assertEqual((live.requests, live.actions, live.applied), (1, 1, 1))

    async def test_monitor_refuses_busy_outside_or_ambiguous_window_without_stopping_another_owner(self):
        live = self.live(screen=True, grant=True)
        for change, reason in ((dict(active=False), "target_not_in_foreground"),
                               (dict(bounds=[-102, 5, 800, 600]), "window_outside_screen")):
            with patch.dict(self.window.rows[0], change):
                await live.accept("text", REQUEST)
                self.assertEqual(self.events[-1]["reason"], reason)
        with patch.dict(self.window.rows[1], active=True):
            await live.accept("text", REQUEST)
            self.assertEqual(self.events[-1]["reason"], "target_not_in_foreground")
        self.assertFalse(self.window.calls("skyuse_start"))
        self.window.busy = True
        await live.accept("text", REQUEST)
        self.assertEqual(self.events[-1]["reason"], "input_unavailable")
        self.assertIsNone(live.controller)
        self.assertFalse(self.window.calls("skyuse_run") or self.window.calls("skyuse_stop"))

    async def test_monitor_survives_control_busy_on_spoken_app_request(self):
        live = self.live(screen=True, grant=True, extra=("--mic", "--stt", "parakeet:v3"))

        def occupied(method, **args):
            if method == "skyuse_start":
                # The in-process Windows backend raises instead of returning an error dict.
                raise ControlBusy(BUSY)
            return self.window._invoke(method, **args)

        self.window.invoke.side_effect = occupied
        self.assertTrue(live.inbox.claim_voice())
        with patch.dict(self.window.rows[0], bounds=[-102, 5, 800, 600]):
            await live.accept("mic", "Öffne Outlook")
        self.assertEqual((live.status, self.events[-1]["reason"]), ("needs_input", "input_unavailable"))
        self.assertEqual(len(self.window.calls("skyuse_start")), 1)
        self.assertFalse(any(self.window.calls(op) for op in ("skyuse_apps", "skyuse_run", "skyuse_stop")))
        self.assertIsNone(live.controller)
        self.assertFalse(live.inbox.active)
        self.assertEqual(live.state()["window"], SCREEN)

    async def test_lost_lease_between_binding_and_dispatch_cancels_input(self):
        live = self.live(screen=True, grant=True)
        await live.accept("text", REQUEST)
        self.window.session._input_owner = object()
        with self.assertRaisesRegex(mod.Halt, "input_ownership_lost"):
            await live.job
        with self.assertRaisesRegex(mod.Halt, "input_ownership_lost"):
            live.settle()
        self.assertFalse(self.window.calls("skyuse_run"))
        self.assertIsNone(live.controller)
        self.assertFalse(live.inbox.active)
        self.assertEqual(self.screen.token, live.token)

    async def test_stop_before_dispatch_releases_both_owned_sessions_and_indicator(self):
        opts = cli.arguments([*MONITOR, *GRANT, "--seconds", "1", "--text", REQUEST])
        opts.window, opts.region = SCREEN, [0, 0, 1280, 960]
        def post(row):
            self.events.append(row)
            if row["status"] == "working":
                live.inbox.submit("stop")
        live = mod.Live(self.screen, opts, self.screen.target, post)
        end = await live.run()
        self.events.append(end)
        self.assertEqual((end["reason"], end["applied"]), ("user_stop", 0))
        self.assertFalse(self.window.calls("skyuse_run"))
        for src in (self.screen, self.window):
            self.assertEqual(len(src.calls("skyuse_start")), 1)
            self.assertEqual(len(src.calls("skyuse_stop")), 1)
            self.assertIsNone(src.token)
        self.assertIsNone(live.controller)
        self.assertIsNone(live.inbox.interrupt)
        self.hud.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
