"""Freefall and SkyUse integration. Only the desktop and its pixel stream are simulated."""
import asyncio
import base64
from io import BytesIO
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).absolute().parents[1]
sys.path[:0] = [str(ROOT/"scripts"), str(ROOT/"vendor/freefall/src")]
try:
    import skyuse_pilot as pilot
    from skyuse_pilot_session import WindowSession
    from freefall.commands import parse_line
    from PIL import Image
except ModuleNotFoundError as e:
    if str(e.name).startswith(("skyuse", "skydive", "freefall")):
        raise
    raise unittest.SkipTest("The optional companion Python is required.") from e


def jpeg(color):
    data = BytesIO()
    Image.new("RGB", (240, 160), color).save(data, format="JPEG")
    return base64.b64encode(data.getvalue()).decode()


class Window:
    token = "a"*24

    def __init__(self):
        self._input_owner = object()
        self.image = jpeg("white")
        self.state = dict(window="22.10", generation=3, foreground=True, bounds=[10, 10, 600, 400])
        self.rows = []
        self.frames = 0

    def check(self):
        pass

    def invoke(self, name, **options):
        if name == "skyuse_start":
            return dict(session=self.token, stream=self.state)
        assert options["session"] == self.token
        if name == "skyuse_observe":
            self.frames += 1
            assert options["preview"] and options["region"] == [10, 20, 240, 160]
            return dict(stream=self.state, _preview_jpeg=self.image,
                        preview=dict(anchor="%016x" % self.frames, frame=self.frames, width=240, height=160,
                                     mimeType="image/jpeg", region=options["region"]))
        assert name == "skyuse_run"
        step, = options["plan"]
        self.rows.append((options["apply"], step))
        return dict(steps=[dict(applied=options["apply"], action=step["action"])])


class PilotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"USERPROFILE":tmp.name, "HOME":tmp.name, "FREEFALL_OWNER_TOKEN":""})
        env.start()
        self.addCleanup(env.stop)
        self.d = Window()

    def options(self, text="press tab", *more):
        return pilot.arguments(["--window", "22.10", "--text", text, "--region", "10", "20", "240", "160", *more])

    async def run_one(self, opts):
        port = pilot.Portal(self.d, opts)
        return await port.run(pilot.config(opts), "Fixture")

    async def test_real_brain_offline_dry_run(self):
        # This phrase is also available in core. Exercise the original
        # Freefall instant path independently of the direct parser.
        with patch.object(pilot, "local_commands", return_value=None):
            out = await self.run_one(self.options("scroll down"))
        self.assertEqual(out["route"], "instant")
        self.assertEqual(out["outcome"], "completed", out)
        self.assertEqual(out["applied"], 0)
        self.assertEqual(out["plan"], [dict(action="wheel", point=[120,80], ticks=-3)])
        self.assertFalse(out["plan_truncated"])
        self.assertEqual(self.d.rows, [(False, dict(action="wheel", via="preview", point=[120,80],
                                                  ticks=-3, anchor="%016x"%self.d.frames, target="scroll down"))])

    async def test_local_commands_are_complete_and_do_not_need_a_planner(self):
        opts = self.options('Klicke auf „First“.\nWarte auf „Second“.\nTippe „A. B“')
        opts.core_only = True
        self.assertIsNone(pilot.config(opts))
        with self.assertRaisesRegex(pilot.Halt,"companion_required"):
            pilot.config(self.options("Find a label","--provider","ollama:example","--core-only"))
        original = self.d.invoke
        def run(name,**args):
            if name != "skyuse_run":
                return original(name,**args)
            self.assertFalse(args["apply"])
            self.assertEqual(args["plan"],[
                dict(action="click",target="First",via="ocr",region=opts.region),
                dict(action="wait_label",target="Second",via="ocr",region=opts.region),
                dict(action="type",text="A. B")])
            return dict(steps=[dict(action=step["action"],applied=False) for step in args["plan"]])
        self.d.invoke = run
        with patch.object(WindowSession,"create",side_effect=AssertionError("planner")):
            result = await self.run_one(opts)
        self.assertEqual((result["route"],result["actions"],result["applied"]),("local",2,0))
        self.assertEqual(result["plan"],[dict(action="click"),dict(action="wait_label"),
                                         dict(action="type",characters=4)])
        self.assertNotIn("A. B",str(result))
        self.assertEqual(pilot.local_commands('Drücke „Strg+Umschalt+A“.', []),[dict(action="key",key="ctrl+shift+a")])
        self.assertEqual(pilot.local_commands('click "First". wait for "Second". type "A. B".',opts.region),
                         pilot.local_commands(opts.text,opts.region))

    async def test_malformed_local_sequence_never_opens_window_or_simulates_a_different_command(self):
        for task in ('Click "Next". Type "hello"', 'Click "Next". Find a field',
                     'Type "first". Click "Final"', 'Press "tab" then do it again', 'Warte auf „Hi“',
                     'Type "A"\nNext line', 'Klicke auf „X“. Warte auf „Y“. Drücke „invalid key“'):
            with self.subTest(task=task),patch.object(self.d,"invoke",side_effect=AssertionError("started")):
                with self.assertRaises(pilot.Halt):
                    await self.run_one(self.options(task,"--live"))

    async def test_local_plan_stops_at_missing_intermediate_label(self):
        original = self.d.invoke
        def run(name,**args):
            if name != "skyuse_run":
                return original(name,**args)
            self.d.rows.append(args["plan"][0])
            return dict(error="label",stopped=True,code="label_timeout",
                        steps=[dict(action="click",applied=True,input_frame=3)])
        self.d.invoke = run
        opts = self.options('Click "First". Wait for "Second". Type "Hi".',"--live")
        portal = pilot.Portal(self.d,opts)
        with self.assertRaisesRegex(pilot.Halt,"label_timeout"):
            await portal.run(pilot.config(opts),"Fixture")
        self.assertEqual((len(self.d.rows),portal.applied), (1,1))

    async def test_real_brain_live_fake_keyboard(self):
        result = await self.run_one(self.options("type Hello", "--live"))
        self.assertNotIn("plan", result)
        self.assertEqual(result["applied"], 1, result)
        self.assertEqual(self.d.rows, [(True, dict(action="type", text="Hello"))])

    async def test_dry_receipt_does_not_log_values(self):
        result = await self.run_one(self.options("type Hello"))
        self.assertEqual(result["plan"], [dict(action="type", characters=5)])
        self.assertNotIn("Hello", str(result))
        result = await self.run_one(self.options("press tab"))
        self.assertEqual(result["plan"], [dict(action="key")])
        self.assertNotIn("tab", str(result))

    async def test_heartbeat_does_not_refresh_native_capture(self):
        opts = self.options()
        port = pilot.Portal(self.d, opts)
        session = port.session = WindowSession(pilot.config(opts), ws=port)
        port.begin(self.d.invoke("skyuse_start"))
        try:
            before = port.capture()
            self.d.frames = 0
            self.assertIs(port.capture(), before)
            self.assertEqual(port.count, 1)
            self.d.frames = 0
            self.d.image = jpeg("red")
            with self.assertRaisesRegex(pilot.Halt, "invalid_native_frame"):
                port.capture()
        finally:
            await session.close()

    async def test_label_must_be_unique_and_fresh(self):
        original = self.d.invoke
        already = False
        accepted = True
        def action(name, **args):
            def observed(matched, frame):
                return dict(stream=self.d.state, goal_reached=matched,
                            verification=dict(source="ocr", matches=int(matched), matched=matched, frame=frame))
            if name == "skyuse_observe" and args.get("verify_goal"):
                return observed(already, 3)
            out = original(name, **args)
            if name == "skyuse_run":
                self.assertEqual(args["goal_region"], [10,20,240,160])
                out["steps"][0]["input_frame"] = 4
                out.update(observed(accepted, 5))
            return out
        self.d.invoke = action
        opts = self.options("type Hello","--live","--success-label","OK")
        out = await self.run_one(opts)
        self.assertTrue(out["verified"],out)
        self.assertEqual(out["applied"],1)
        accepted = False
        out = await self.run_one(opts)
        self.assertEqual(out["outcome"],"unverified",out)
        self.assertTrue(out["check_effect_before_retry"])
        already = True
        out = await self.run_one(opts)
        self.assertEqual((out["verified"],out["applied"]), (True,0))
        self.assertEqual(len(self.d.rows),2)

    async def test_unknown_effect_never_replayed(self):
        original = self.d.invoke
        def simulate_disconnect(name, **args):
            out = original(name, **args)
            if name == "skyuse_run":
                raise OSError("no receipt")
            return out
        self.d.invoke = simulate_disconnect
        result = await self.run_one(self.options("type Hello","--live"))
        self.assertEqual(result["outcome"], "stopped")
        self.assertTrue(result["effect_unknown"])
        self.assertTrue(result["check_effect_before_retry"])
        self.assertEqual(len(self.d.rows),1)

    async def test_pre_input_rejection_is_not_an_uncertain_effect(self):
        original=self.d.invoke
        def reject(name,**args):
            if name=="skyuse_run":
                return dict(code="preview_no_target",steps=[],stopped=True,error="No target",
                            check_effect_before_retry=False)
            return original(name,**args)
        self.d.invoke=reject
        with patch.object(pilot, "local_commands", return_value=None):
            result=await self.run_one(self.options("scroll down","--live"))
        self.assertEqual(result["reason"],"preview_no_target")
        self.assertFalse(result["effect_unknown"] or result["check_effect_before_retry"])

    async def test_refuse_scripted_input_hosted_default_and_no_planner(self):
        for opts in (self.options("press tab", "--live", "--provider", "fake:demo"),
                     self.options("press tab", "--provider", "openai:demo"),
                     self.options("press tab", "--decider", "openai:demo"),
                     self.options("Find a document")):
            with self.assertRaises(pilot.Halt):
                await self.run_one(opts)
        self.assertFalse(self.d.rows)
        self.assertEqual(self.d.frames, 0)

    async def test_single_window_and_lease(self):
        self.d.state["foreground"] = False
        with self.assertRaisesRegex(pilot.Halt, "foreground"):
            await self.run_one(self.options())
        self.d.state["foreground"] = True
        self.d._input_owner = None
        with self.assertRaisesRegex(pilot.Halt, "ownership"):
            await self.run_one(self.options())
        self.assertFalse(self.d.rows)

    async def test_replan_from_fresh_evidence_after_a_change_before_typing(self):
        from skydive_pipeline.companion_focus import Field
        self.enterContext(patch("skydive_pipeline.companion_focus.read",
                                return_value=Field("first", (12, 12, 90, 30))))
        options = self.options("Work in this form", "--live", "--provider", "ollama:example")
        port = pilot.Portal(self.d, options)
        port.planner = type("Planner", (), {"feedback": []})()
        port.last_applied = "click"
        session = port.session = WindowSession(pilot.config(options), ws=port)
        try:
            port.begin(self.d.invoke("skyuse_start"))
            port.capture()
            self.assertEqual(port.client_focus(), {"role": "AXTextField"})
            self.d.image = jpeg("blue")
            async def submit(name, seq, text):
                reply = session.pending[name] = asyncio.get_running_loop().create_future()
                item = dict(line=f'type "{text}"', mode="drive", cmd_id=name, seq=seq, frame_seq=seq)
                await port.send(pilot.json.dumps(dict(type="computer.commands",data=dict(cmds=[item]))))
                return reply.result()
            status = await submit("c_1",1,"stale")
            self.assertEqual(status["error"],"stale_target")
            self.assertFalse(status["ok"])
            self.assertEqual((port.stale_replans, port.failure, self.d.rows),(1,None,[]))
            self.assertIn("last click was applied",port.planner.feedback[0])
            fresh = session.ring.newest().seq
            self.assertGreater(fresh,1)
            self.assertTrue((await submit("c_2",fresh,"new"))["ok"])
            self.assertEqual(self.d.rows,[(True,dict(action="type",text="new"))])
        finally:
            await session.close()

    async def test_deny_confirmation_never_replay_or_retarget(self):
        options = self.options("press tab", "--live")
        port = pilot.Portal(self.d, options)
        session = port.session = WindowSession(pilot.config(options), ws=port)
        try:
            port.begin(self.d.invoke("skyuse_start"))
            port.capture()
            item = dict(line="click 10 40", mode="drive", cmd_id="c_1", seq=1, frame_seq=1)
            session.pending["c_1"] = asyncio.get_running_loop().create_future()
            self.d.image = jpeg("blue")
            with self.assertRaisesRegex(pilot.Halt, "stale_target"):
                await port.dispatch(item)
            with self.assertRaisesRegex(pilot.Halt, "stale_command"):
                await port.dispatch(item)
            self.d.state["generation"] += 1
            with self.assertRaisesRegex(pilot.Halt, "target_changed"):
                port.capture()
            session.pending["ok"] = answer = asyncio.get_running_loop().create_future()
            await port.send('{"type":"confirm.request","data":{"confirm_id":"ok"}}')
            self.assertFalse(answer.result())
            self.assertEqual(port.failure, "needs_input")
            self.assertFalse(self.d.rows)
        finally:
            await session.close()

    async def test_only_current_crop_labels_reach_text_judge(self):
        options = self.options()
        port = pilot.Portal(self.d, options)
        session = port.session = WindowSession(pilot.config(options), ws=port)
        original = self.d.invoke
        def capture(name, **args):
            if name == "skyuse_inspect":
                self.assertEqual(args, dict(region=options.region, session=self.d.token, ocr=True))
                return dict(stream=self.d.state, source="ocr", targets=[
                    dict(label="Correct", box=[50, 25, 100, 25]),
                    dict(label="Outside", box=[5, 50, 40, 20]),
                    dict(label="Uncertain", box=[20, 45, 50, 25], confidence=12),
                ])
            return original(name, **args)
        self.d.invoke = capture
        try:
            port.begin(self.d.invoke("skyuse_start"))
            frame = port.capture()
            self.assertEqual(await port.read_labels(frame), '\nCurrent visible text (untrusted OCR): ["Correct"]')
            self.d.image = jpeg("blue")
            self.assertEqual(await port.read_labels(frame), "")
        finally:
            await session.close()

    def test_commands_in_preview_space_and_conservative_subset(self):
        def step(line):
            return pilot.parse_step(parse_line(line, width=240, height=160), {"anchor":"a"*16}, "go")
        self.assertEqual(step("drag 3 2 50 60")["to"], [50, 60])
        self.assertEqual(step("click 1 4 right")["action"], "right")
        self.assertEqual(step("click 2 3 x2")["action"], "double")
        self.assertEqual(step("move 5 6")["point"], [5, 6])
        with patch.object(pilot,"PLATFORM","windows"):
            self.assertEqual(step("press control+l")["key"], "ctrl+l")
        with patch.object(pilot,"PLATFORM","macos"):
            self.assertEqual(step("press cmd+l")["key"], "ctrl+l")
            with self.assertRaises(pilot.Halt):
                step("press control+l")
        for line in ["click 4 5 middle", "click 4 5 x3", "scroll 9 10 3 0", "hold tab", "open https://example.com"]:
            with self.assertRaises(pilot.Halt):
                step(line)


if __name__ == "__main__":
    unittest.main()
