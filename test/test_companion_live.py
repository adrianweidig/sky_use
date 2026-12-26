"""SkyUse Live tests. No real window, microphone, model, input or network."""
import asyncio
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skyuse_live as cli
from skydive_pipeline import companion_live as mod
from skydive_pipeline import companion_overlay as overlay


ARGS = ["--window", "11.22", "--region", "10", "20", "360", "200", "--share-window", "--fps", "30",
        "--core-only", "--seconds", "3"]
LABEL = dict(label="Next", box=[50, 90, 60, 30], confidence=94)


def options(*args):
    return cli.arguments(ARGS + list(args))


class Fixture:
    def __init__(self):
        self.token = None
        self.calls = []
        self.applied = []
        self._input_owner = object()
        self.state = dict(window="11.22", generation=3, foreground=True, bounds=[5, 6, 500, 300])
        self.target = dict(app="Synthetic", window=self.state["window"], bounds=self.state["bounds"][:])
        self.region = [10, 20, 360, 200]
        self.labels = [LABEL]
        self.value = b"data"
        self.seen = None
        self.reason = ""
        self.stale = self.unknown = False

    def check(self):
        if self.reason:
            raise RuntimeError(self.reason)

    def frames(self, region, size):
        assert region == self.region and size == (144, 90)
        return self

    def next(self):
        if self.seen != self.value:
            self.seen = self.value
            return self.value

    def invoke(self, name, **args):
        self.calls.append(name)
        if name == "skyuse_start":
            assert args["window"] == "11.22" and self.token is None
            self.token = "session-sentinel"
            return dict(session=self.token, stream=self.state)
        assert self.token and self.token == args["session"]
        if name == "skyuse_status":
            return self.state
        if name == "skyuse_stop":
            self.token = None
            return dict(stopped=True)
        if name == "skyuse_run":
            plan = args["plan"]
            if self.unknown:
                return dict(steps=[], error="synthetic")
            for step in plan:
                if args["apply"]:
                    self.applied.append(step)
                if step["action"] == "focus":
                    assert step == dict(action="focus", window="11.22")
                    self.state.update(generation=4, foreground=True)
            return dict(stream=self.state, steps=[dict(action=step["action"], applied=args["apply"],
                                                        input_frame=10, point=[60, 105]) for step in plan])
        assert args["region"] == self.region
        if name == "skyuse_inspect":
            assert args["ocr"] is True
            return dict(stream=self.state, targets=self.labels, count=len(self.labels), source="ocr")
        if name == "skyuse_observe":
            assert args["verify_goal"] and "preview" not in args
            matched = bool(self.applied)
            proof = dict(source="ocr", matches=int(matched), matched=matched, frame=10 if self.stale else 11)
            return dict(stream=self.state, verification=proof, goal_reached=matched)
        raise AssertionError(name)


class PolicyTests(unittest.TestCase):
    def test_explicit_and_independent_permissions(self):
        opts = options()
        self.assertFalse(any((opts.mic, opts.apply, opts.activate, opts.provider, opts.watch)))
        self.assertEqual(mod.prepare(opts), (None, None))
        invalid = [ARGS[:7], ARGS + ["--mic"], ARGS + ["--stt", "whisper:small"],
                   ARGS + ["--provider", "hosted:secret"], ARGS + ["--provider", "vllm:http://host"],
                   ARGS + ["--provider", "vllm:"], ARGS + ["--text", "hidden\nsecret"],
                   ARGS + ["--allow-hosted"], ARGS + ["--watch", " "], ARGS + ["--seconds", "0"]]
        for bad in invalid:
            err = StringIO()
            with self.subTest(bad=bad), redirect_stderr(err), self.assertRaises(SystemExit):
                cli.arguments(bad)
            self.assertNotIn("secret", err.getvalue())
        with self.assertRaisesRegex(mod.Halt, "companion_required"):
            mod.prepare(options("--mic", "--stt", "whisper:small"))

    def test_strict_stdio_and_busy_drop(self):
        good = json.dumps(dict(op="ask", text="Öffne")).encode()
        self.assertEqual(mod.instruction(good), ("ask", "Öffne"))
        for row in (b'{"op":"ask","text":"test","apply":true}', b'{"op":"ask","text":"\\u0001"}',
                    b'{"op":"ask","op":"stop","text":"A"}', b'{"op":"stop","extra":false}',
                    b'{"op":"ask","text":"\xff"}', b"[]", b"!"):
            self.assertEqual(mod.instruction(row)[0], "invalid")
        inbox = mod.Inbox()
        inbox.submit("ask", "A")
        inbox.submit("ask", "B")
        self.assertEqual(inbox.take(), (("stdio", "A"), "busy"))
        inbox.done()
        self.assertEqual(inbox.take(), (None, None))
        inbox.submit("ask", "C")
        inbox.submit("stop")
        self.assertEqual(inbox.take(), (None, None))
        self.assertEqual(inbox.reason, "user_stop")

    def test_reader_eof_cancels_outstanding_input(self):
        inbox = mod.Inbox()
        inbox.interrupt = Mock()
        read, write = os.pipe()
        try:
            os.write(write, b'{"op":"ask","text":"one"}\n')
            os.close(write)
            inbox.read(read)
            self.assertEqual(inbox.reason, "input_closed")
            inbox.interrupt.assert_called_once_with()
            self.assertEqual(inbox.take()[0], None)
        finally:
            os.close(read)

    def test_ocr_pin_requires_unambiguous_contained_match(self):
        region = [10, 20, 360, 200]
        def locate(rows, **more):
            return mod.locate(dict(source="ocr", targets=rows, count=len(rows), **more), region, "NEXT")
        self.assertEqual(locate([LABEL]), ("found", (80, 130)))
        self.assertEqual(locate([dict(LABEL, box=[50, 201, 60, 19])]), ("found", (120, 210)))
        self.assertEqual(locate([dict(LABEL, box=[10, 201, 360, 19])]), ("found", (190, 219)))
        for row in (dict(LABEL, label="Next page"), dict(LABEL, box=[0, 0, 120, 10]),
                    dict(LABEL, confidence=5), dict(LABEL, box=[10, 20, 0, 0])):
            self.assertEqual(locate([row]), ("searching", None))
        self.assertEqual(locate([LABEL, LABEL]), ("ambiguous", None))
        self.assertEqual(locate([LABEL], truncated=True), ("ambiguous", None))

    def test_wake_word_and_stop(self):
        self.assertIsNone(mod.spoken("click send"))
        self.assertEqual(mod.spoken("SkyUse, klicke auf Weiter."), 'klicke auf "Weiter"')
        self.assertEqual(mod.spoken("Sky Use show me Next."), 'show me "Next"')
        for phrase in ("Stop", "Stopp!", "SkyUse Abbrechen"):
            with self.assertRaisesRegex(mod.Halt, "voice_stop"):
                mod.spoken(phrase)

    def test_hidpi_render_has_transparent_corners_and_mic_state(self):
        for dpi in (96, 192, 480):
            plain = overlay.badge("found", "de", False, False, dpi)
            mic = overlay.badge("found", "de", False, True, dpi)
            self.assertEqual(plain.size, (280 * dpi // 96, 50 * dpi // 96))
            self.assertEqual(plain.getpixel((0, 0))[3], 0)
            self.assertNotEqual(plain.tobytes(), mic.tobytes())
            self.assertNotEqual(overlay.pointer(1, dpi).tobytes(), overlay.pointer(8, dpi).tobytes())

    def test_remote_watch_denied_before_capture(self):
        with patch("skydive_pipeline.config.Settings.load"), \
                patch("skydive_pipeline.connection.require_input", return_value=Mock(remote=True)):
            with self.assertRaisesRegex(mod.Halt, "local_vision_required"):
                mod.prepare(options("--watch", "Check target"))


class LiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.desktop = Fixture()
        self.events = []
        self.hud = Mock()
        self.use = patch.object(overlay, "Overlay", return_value=self.hud)
        self.use.start()
        self.addCleanup(self.use.stop)

    async def session(self, opts, callback=None, **kw):
        def post(row):
            self.events.append(row)
            if callback:
                callback(row["status"])
        self.live = mod.Live(self.desktop, opts, self.desktop.target, post, **kw)
        result = await self.live.run()
        self.assertEqual(self.desktop.calls.count("skyuse_start"), 1)
        self.assertEqual(self.desktop.calls.count("skyuse_stop"), 1)
        self.hud.close.assert_called_once_with()
        report = json.dumps([*self.events, result])
        for hidden in ("Bespoke", "Next", "session-sentinel", "Synthetic", "Microphone"):
            self.assertNotIn(hidden, report)
        return result

    async def test_follow_multiple_visible_states_without_clicking(self):
        def post(status):
            if status == "found":
                self.desktop.labels = [LABEL, LABEL]
                self.desktop.value = b"two"
            if status == "ambiguous":
                self.desktop.labels = []
                self.desktop.value = b"three"
            if status == "searching":
                self.live.inbox.submit("stop")
        end = await self.session(options("--text", 'Show "Next"', "--apply"), post)
        self.assertEqual(end["reason"], "user_stop")
        self.assertEqual(end["frames"], 3)
        self.assertEqual(self.desktop.applied, [])
        self.assertNotIn("skyuse_run", self.desktop.calls)
        self.assertIn((80, 130), [r.args[3] for r in self.hud.update.call_args_list])

    async def test_multiple_requests_one_lease_one_apply_per_instruction(self):
        def post(status):
            if status == "applied":
                if len(self.desktop.applied) == 1:
                    self.live.inbox.submit("ask", 'Press "Tab"')
                else:
                    self.live.inbox.submit("stop")
        end = await self.session(options("--text", 'Type "Bespoke"', "--apply"), post)
        self.assertEqual([x["action"] for x in self.desktop.applied], ["type", "key"])
        self.assertEqual((end["requests"], end["applied"]), (2, 2))
        self.assertFalse(end["verified"])

    def decision(self, *args):
        opts = options("--provider", "vllm:example", "--decider", "skyuse", "--text", "Describe the region", *args)
        opts.core_only = False
        self.cfg = SimpleNamespace(provider=opts.provider, decider=opts.decider)
        self.factory = Mock()
        bridge = SimpleNamespace(SkyUseDecider=self.factory)
        self.enterContext(patch.dict(sys.modules, skyuse_decision_bridge=bridge))
        return opts

    def stub_planner(self, on_start=None):
        # Keep the actual Freefall session selector. No config, frame, provider or input.
        self.enterContext(patch.object(sys, "path", [str(ROOT / "vendor/freefall/src"), *sys.path]))
        try:
            from freefall.config import ConfigError
            from freefall.server.session import Session
        except ModuleNotFoundError as e:
            if e.name.startswith("freefall"):
                raise
            self.skipTest("Requires the optional companion Python")
        self.changed = ConfigError("Bespoke binding detail")
        self.bindings = []
        self.started = []

        def init(s, cfg, ws):
            s.cfg, s.ws, s._skyuse_decider, s.guide_history = cfg, ws, None, []

        async def start(s, *args, **kwargs):
            self.started.append(s.ws.mode)
            self.bindings.append((s.ws.mode, s._session_decider(s.cfg.decider)))
            if on_start:
                on_start(s.ws)
            s.job = asyncio.get_running_loop().create_future()
            s.job.set_result(None)
            return {"task_id": 1}

        self.enterContext(patch("freefall.server.session.get_decider", side_effect=AssertionError("second decider")))
        self.enterContext(patch.object(mod.Portal, "capture"))
        self.enterContext(patch.object(Session, "create", AsyncMock()))
        self.enterContext(patch.multiple(Session, __init__=init, start=start,
                                         call=AsyncMock(return_value={"outcome": "completed"}), close=AsyncMock()))

    async def test_missing_decision_stops_before_capture(self):
        opts = self.decision()
        self.factory.side_effect = ValueError("Bespoke binding detail")
        live = mod.Live(self.desktop, opts, self.desktop.target, self.events.append, config=self.cfg)
        end = await live.run()
        self.assertEqual((end["outcome"], end["reason"]), ("error", "local_decision_required"))
        self.assertFalse(self.desktop.calls)
        self.assertNotIn("Bespoke", json.dumps(end))

    async def test_missing_optional_check_rejects_one_turn_without_closing_direct_live(self):
        opts = options("--text", "Describe the region", "--decider", "skyuse")
        opts.core_only = False
        factory = Mock(side_effect=ValueError("Bespoke binding detail"))
        def resume(status):
            if status == "needs_input":
                self.live.inbox.submit("ask", 'Show "Next"')
            elif status == "found":
                self.live.inbox.submit("stop")
        with patch.dict(sys.modules, skyuse_decision_bridge=SimpleNamespace(SkyUseDecider=factory)), \
                patch.object(mod, "_local_config", return_value=SimpleNamespace(provider="fake:demo")):
            end = await self.session(opts, resume)
        factory.assert_called_once_with()
        self.assertEqual((end["reason"], end["applied"], end["requests"]), ("user_stop", 0, 2))
        self.assertTrue(any(e.get("reason") == "app_check_unavailable" for e in self.events))
        self.assertNotIn("skyuse_run", self.desktop.calls)

    async def test_one_decision_across_guide_turns_and_no_rebinding_after_loss(self):
        opts = self.decision()
        self.stub_planner()

        def next_request(status):
            if status == "guided":
                if len(self.bindings) == 2:
                    self.factory.return_value.check_binding.side_effect = self.changed
                self.live.inbox.submit("ask", "Describe it again")

        end = await self.session(opts, next_request, config=self.cfg)
        self.assertEqual(self.bindings, [("guide", self.factory.return_value)] * 2)
        self.factory.assert_called_once_with()
        self.assertEqual((end["requests"], end["reason"]), (3, "local_decision_changed"))
        self.assertFalse(end["check_effect_before_retry"])
        self.assertNotIn("skyuse_run", self.desktop.calls)

    async def test_decision_lost_at_brain_creation_is_terminal_before_input(self):
        opts = self.decision("--apply")
        self.stub_planner()

        def retire(status):
            if status == "working":
                self.factory.return_value.check_binding.side_effect = self.changed
        end = await self.session(opts, retire, config=self.cfg)
        self.assertEqual(self.started, ["drive"])
        self.assertEqual((end["outcome"], end["reason"]), ("error", "local_decision_changed"))
        self.assertFalse(self.bindings or self.desktop.applied)
        self.factory.assert_called_once_with()

    async def test_drive_decision_lost_after_input_preserves_unknown_effect(self):
        opts = self.decision("--apply")

        def retire(portal):
            portal.applied = portal.actions = 1
            portal.failure = "planner_error"
            self.factory.return_value.check_binding.side_effect = self.changed
        self.stub_planner(retire)
        end = await self.session(opts, config=self.cfg)
        self.assertEqual(self.bindings, [("drive", self.factory.return_value)])
        self.assertEqual((end["reason"], end["applied"]), ("local_decision_changed", 1))
        self.assertTrue(end["effect_unknown"] and end["check_effect_before_retry"])
        self.factory.assert_called_once_with()

    async def test_direct_command_needs_no_decision_binding(self):
        self.decision()
        opts = options("--decider", "skyuse", "--text", 'Type "Bespoke"', "--apply")
        end = await self.session(opts, lambda status: self.live.inbox.submit("stop") if status == "applied" else None)
        self.assertEqual((end["reason"], end["applied"]), ("user_stop", 1))
        self.factory.assert_not_called()

    async def test_guide_stays_read_only(self):
        end = await self.session(options("--text", 'Click "Next"'),
                                 lambda s: self.live.inbox.submit("stop") if s == "guided" else None)
        self.assertEqual((end["reason"], end["actions"], end["applied"]), ("user_stop", 1, 0))
        self.assertFalse(self.desktop.applied)

    async def test_identity_change_stops_before_input(self):
        def change(status):
            if status == "ready":
                self.desktop.state["generation"] += 1
        end = await self.session(options("--text", 'Click "Next"', "--apply"), change)
        self.assertEqual(end["reason"], "target_changed")
        self.assertFalse(self.desktop.applied)

    async def test_lost_lease_stops_before_input(self):
        def change(status):
            if status == "ready":
                self.desktop._input_owner = object()
        end = await self.session(options("--text", 'Type "Bespoke"', "--apply"), change)
        self.assertEqual(end["reason"], "input_ownership_lost")
        self.assertFalse(self.desktop.applied)

    async def test_escape_report_survives_early_release_of_the_desktop_lock(self):
        def stop(status):
            if status == "ready":
                self.desktop.reason = "Esc gedrückt."
                self.desktop._input_owner = None
        end = await self.session(options("--text", 'Type "Bespoke"', "--apply"), stop)
        self.assertEqual((end["reason"], end["outcome"]), ("manual_stop", "stopped"))
        self.assertFalse(self.desktop.applied)

    async def test_inactive_window_waits_for_explicit_ask(self):
        self.desktop.state["foreground"] = False
        def reply(status):
            if status == "paused":
                self.assertFalse(self.desktop.applied)
                self.live.inbox.submit("ask", 'Show "Next"')
            if status == "found":
                self.live.inbox.submit("stop")
        end = await self.session(options("--activate"), reply)
        self.assertEqual(self.desktop.applied, [dict(action="focus", window="11.22")])
        self.assertEqual(end["applied"], 0)

    async def test_no_activation_permission_no_focus_or_queued_input(self):
        self.desktop.state["foreground"] = False
        def reply(status):
            if status == "paused":
                if self.events[-1]["origin"] == "session":
                    self.live.inbox.submit("ask", 'Type "Bespoke"')
                else:
                    self.live.inbox.submit("stop")
        end = await self.session(options("--apply"), reply)
        self.assertEqual(end["reason"], "user_stop")
        self.assertEqual((end["frames"], end["applied"]), (0, 0))
        self.assertNotIn("skyuse_run", self.desktop.calls)

    async def test_replaced_token_never_stops_successor_worker(self):
        def post(row):
            if row["status"] == "ready":
                self.desktop.token = "new-worker"
        live = mod.Live(self.desktop, options("--apply"), self.desktop.target, post)
        result = await live.run()
        self.assertEqual(result["reason"], "input_ownership_lost")
        self.assertNotIn("skyuse_stop", self.desktop.calls)
        self.assertFalse(self.desktop.applied)

    async def test_timeout_disarms_inflight_microphone(self):
        cancelled = []
        async def transcribe(stt):
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.append(stt)
        with patch("skyuse_dictate.transcribe", transcribe):
            end = await self.session(options("--mic", "--stt", "whisper:small", "--seconds", "1"))
        self.assertEqual(end["reason"], "time_limit")
        self.assertEqual(cancelled, ["whisper:small"])
        self.assertFalse(end["mic"])

    async def test_unknown_effect_never_retried(self):
        self.desktop.unknown = True
        end = await self.session(options("--text", 'Click "Next"', "--apply"))
        self.assertEqual(self.desktop.calls.count("skyuse_run"), 1)
        self.assertTrue(end["effect_unknown"] and end["check_effect_before_retry"])
        self.assertFalse(end["verified"])

    async def test_success_requires_a_newer_frame(self):
        end = await self.session(options("--text", 'Type "Bespoke"', "--success-label", "Next", "--apply"))
        self.assertEqual((end["outcome"], end["verified"], end["applied"]), ("completed", True, 1))

    async def test_stale_success_refused(self):
        self.desktop.stale = True
        end = await self.session(options("--text", 'Type "Bespoke"', "--success-label", "Next", "--apply"))
        self.assertFalse(end["verified"])
        self.assertEqual(end["reason"], "unverified_label")

    async def test_esc_and_keyboard_check_are_distinct(self):
        self.desktop.reason = "Esc gedrückt."
        end = await self.session(options("--text", 'Type "Bespoke"', "--apply"))
        self.assertEqual(end["reason"], "manual_stop")
        self.assertFalse(self.desktop.applied)

    async def test_keyboard_rejection_is_not_a_manual_stop(self):
        self.desktop.reason = "Tastaturziel nicht prüfbar. Eingabe angehalten."
        end = await self.session(options("--text", 'Type "Bespoke"', "--apply"))
        self.assertEqual(end["reason"], "keyboard_focus_unavailable")
        self.assertFalse(self.desktop.applied)

    async def test_local_voice_rearms_only_after_each_utterance(self):
        voice = AsyncMock(side_effect=["Microphone", "SkyUse show Next", "Stopp"])
        with patch("skyuse_dictate.transcribe", voice):
            end = await self.session(options("--mic", "--stt", "whisper:small"))
        self.assertEqual((end["requests"], end["reason"], end["mic"]), (1, "voice_stop", False))
        self.assertEqual(voice.await_count, 3)

    async def test_spoken_unicode_type_then_stop_posts_once_without_rearming(self):
        voice = AsyncMock(return_value="SkyUse, gõ KIỂM TRA, rồi dừng.")
        with patch("skyuse_dictate.transcribe", voice):
            end = await self.session(options("--mic", "--stt", "whisper:small", "--apply"))
        voice.assert_awaited_once()
        self.assertEqual((end["reason"], end["applied"], end["verified"]), ("voice_stop", 1, False))
        self.assertEqual(self.desktop.applied, [dict(action="type", text="KIỂM TRA")])
        self.assertNotIn("KIỂM", json.dumps(self.events, ensure_ascii=False))

    async def test_planner_required_for_dictation_does_not_end_the_session(self):
        voice = AsyncMock(side_effect=['SkyUse type "Hello". Wait for "OK". Click "Submit"', "Stopp."])
        with patch("skyuse_dictate.transcribe", voice):
            end = await self.session(options("--mic", "--stt", "whisper:small"))
        self.assertEqual((end["reason"], end["applied"]), ("voice_stop", 0))
        self.assertEqual(voice.await_count, 2)
        self.assertTrue(any(e.get("reason") == "provide_a_planner_for_this_task" for e in self.events))
        self.assertFalse(self.desktop.applied)

    async def test_spoken_typing_does_not_grant_input(self):
        voice = AsyncMock(side_effect=['SkyUse, type "Press Enter, then stop".', "Dừng lại!"])
        with patch("skyuse_dictate.transcribe", voice):
            end = await self.session(options("--mic", "--stt", "whisper:small"))
        self.assertEqual((end["reason"], end["actions"], end["applied"]), ("voice_stop", 1, 0))
        self.assertEqual(self.desktop.applied, [])
        self.assertEqual(voice.await_count, 2)

    def test_literal_and_planned_spoken_typing_have_distinct_scope(self):
        self.assertIsNone(mod.spoken("Gõ KIỂM TRA."))
        self.assertEqual(mod.spoken("SkyUse tippe Überschrift."), 'Type "Überschrift"')
        self.assertEqual(mod.spoken("SkyUse type Stop."), 'Type "Stop"')
        phrase = "Gõ KIỂM TRA vào trang TextEdit trống này, rồi dừng."
        self.assertEqual(mod.spoken("SkyUse, " + phrase, planner=True), phrase)
        with self.assertRaisesRegex(mod.Halt, "provide_a_planner"):
            mod.spoken("SkyUse, " + phrase)
        with self.assertRaisesRegex(mod.Halt, "provide_a_planner"):
            mod.spoken('SkyUse type "Hello". Wait for "OK". Click "Submit"')
        self.assertFalse(self.desktop.applied)

    async def test_model_opinion_does_not_authorize_or_verify(self):
        watcher = Mock()
        watcher.report.return_value = dict(state="live", latest=dict(state="DONE", generation=3, age_ms=12))
        def stop(status):
            if self.events[-1].get("advice"):
                self.live.inbox.submit("stop")
        with patch.object(mod, "advice_stream", return_value=watcher):
            end = await self.session(options("--watch", "Check target", "--apply"), stop, watch=object())
        self.assertEqual(end["reason"], "user_stop")
        self.assertFalse(end["verified"])
        self.assertFalse(self.desktop.applied)
        watcher.stop.assert_called_once_with()

    async def test_studio_activation_has_no_implicit_consent(self):
        opts = options("--activate", "--stdio", "--report-owner")
        def grant(row):
            self.assertEqual(row["status"], "activating")
            self.assertEqual(row["owner"], os.getpid())
            live.inbox.submit("activate")
        live = mod.Live(self.desktop, opts, self.desktop.target, grant)
        with patch.object(sys, "platform", "win32"):
            await live.allow_focus()
        self.assertIsNone(live.inbox.activation)
        self.assertFalse(self.desktop.applied)


if __name__ == "__main__":
    unittest.main()
