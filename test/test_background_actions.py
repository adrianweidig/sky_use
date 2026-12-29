"""No desktop access. Real Freefall element tables, controlled timing, one input at most."""
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]

from freefall.elements import ElementTable
from skydive_pipeline.background_actions import Request, Refused, perform
from skydive_pipeline import background_flow as flow, draft


def button(name, **extras):
    return dict(title=name, role="button", **extras)


def table(seq, *items):
    return ElementTable(f"tree-{seq}", seq, 400, 300, dict(enumerate(items, 1)))


class App:
    def __init__(self, *frames, mode="background", fail=False):
        self.mode = mode
        self.frames = list(frames)
        self.session = SimpleNamespace(elements=SimpleNamespace(latest=None))
        self.acted = []
        self.fail = fail

    async def call(self, operation, *, lines=None, observed_table=None, observed_box=None):
        if operation == "act":
            self.box = observed_box
            self.acted.append((lines, observed_table))
            if self.fail:
                raise ValueError("lost reply")
            return ["input (ok)"]
        item = self.frames[0]
        if len(self.frames) > 1:
            self.frames.pop(0)
        if item is None:
            return None
        self.session.elements.latest = item
        return dict(mode=self.mode, seq=item.frame_seq, controls_current=True)


class Flow(unittest.IsolatedAsyncioTestCase):
    def plan(self, steps, **kwargs):
        return flow.parse(json.dumps(dict(steps=steps, **kwargs)).encode())

    def app(self, *frames):
        app = App(*frames)
        def newest():
            return SimpleNamespace(seq=app.session.elements.latest.frame_seq,
                                   width=400,height=300,meta={"region":[0,0,400,300]})
        app.session.ring = SimpleNamespace(newest=newest)
        app._active = Mock()
        app.observed = True
        return app

    def execute(self, app, plan):
        return flow.run_flow(app,plan,lambda:None,window="31.7",bounds=(0,0,400,300),apply=True,timeout=.25)

    async def test_preflight_and_local_sequence_fail_closed(self):
        start = dict(action="press",label="Begin",expect="Details")
        end = dict(action="press",label="Details",expect="Complete")
        for invalid in [dict(end, label="Send"), dict(end, action="send"), dict(end, box=[0,0,None,1])]:
            with self.assertRaises(Refused):
                self.plan([start,invalid])
        with self.assertRaises(Refused):
            flow.parse(b'{"steps":[],"steps":[]}')
        plan = self.plan([start,end])
        ready = table(2,button("Details"))
        app = self.app(table(1,button("Begin")),ready,ready,table(3,button("Complete")))
        result = await self.execute(app,plan)
        self.assertTrue(result["effect_verified"],result)
        self.assertEqual(len(app.acted),2)
        app = self.app(table(1,button("Begin")),table(2,button("Details"),button("Details")))
        result = await self.execute(app,plan)
        self.assertEqual((len(app.acted),result["state"]),(1,"ambiguous_result"))
        self.assertTrue(result["check_effect_before_retry"])

    async def test_draft_is_one_checked_value_without_command_lines_or_text_in_receipt(self):
        text = "Café 👋\r\n\r\n" + chr(96)*3 + "\n" + "print(17)\n"*45 + chr(96)*3
        step = dict(action="draft",label="Note",text=text,box=[20,42,210,90])
        for bad in [dict(step,text=" \r\n"),dict(step,text="A\x00B"),dict(step,text="x\ry")]:
            with self.assertRaises(Refused):
                self.plan([bad])
        with self.assertRaises(Refused):
            self.plan([step,dict(action="press",label="Go",expect="Next")])
        item = dict(title="Note",role="field",x=20,y=42,w=210,h=90)
        app = self.app(table(1,item),table(2,item))
        with patch.object(draft,"transact",return_value={"lines":49}) as tx, \
             patch.dict(sys.modules,{"engine": SimpleNamespace(dll=object())}), \
             patch("freefall.safety.acting.acting",return_value=flow.contextlib.nullcontext()):
            result = await self.execute(app,self.plan([step]))
        self.assertTrue(result["effect_verified"],result)
        self.assertFalse(app.acted)
        self.assertEqual([c.kwargs["mode"] for c in tx.call_args_list],["write","verify"])
        self.assertEqual(tx.call_args.args[5],text.replace("\r\n","\n"))
        self.assertNotIn("Caf",json.dumps(result))

    async def test_cached_packet_and_document_mismatch_are_not_verified(self):
        step = dict(action="draft",label="Note",text="A\nB",role="multiline",box=[20,42,210,90])
        item = dict(title="Note",role="document",x=20,y=42,w=210,h=90)
        plan = self.plan([step])
        app = self.app(table(1,item),table(2,item),table(3,item))
        newest = app.session.ring.newest
        def stamped():
            f = newest()
            f.meta["captured"] = 1.0 if f.seq < 3 else 1.5
            return f
        app.session.ring.newest = stamped
        with patch.object(draft,"transact",return_value={}) as tx, \
             patch.dict(sys.modules,{"engine": SimpleNamespace(dll=object())}), \
             patch("freefall.safety.acting.acting",return_value=flow.contextlib.nullcontext()):
            result = await self.execute(app,plan)
            self.assertTrue(result["effect_verified"],result)
            self.assertEqual(stamped().seq,3)
            self.assertTrue(tx.call_args.kwargs["multiline"])
            wrong = self.app(table(1,dict(item,role="field")))
            result = await self.execute(wrong,plan)
            self.assertFalse(result["attempted"])
            self.assertEqual(tx.call_count,2)

    async def test_bound_reader_stops_on_loss_retarget_or_manual_takeover(self):
        from skyuse_background import ReaderGuard, stop_info
        step = dict(action="press", label="Begin", expect="Next")
        for invalid in ("", "b"*23, "A"*24, 42, "b"*24+"\n"):
            with self.assertRaisesRegex(Refused, "invalid_reader"):
                self.plan([step], reader=invalid)
        plan = self.plan([step], reader="b"*24)
        bounds = [0,0,400,300]
        good = dict(access="observe", read_only=True, generation=4, window="31.7", bounds=bounds)
        for loss in (dict(good, stopped=True), dict(good, requires_user_resume=True),
                     dict(good, access="control"), dict(good, window="99.7"), dict(good, generation=5),
                     dict(good, bounds=[1,0,400,300]), OSError()):
            app = self.app(table(1,button("Begin")),table(2,button("Next")))
            reader = ReaderGuard(plan["reader"],"31.7",bounds)
            # Stop after selection and before the first dispatch.
            mock = Mock(side_effect=[good]*4+[loss])
            with patch.dict(sys.modules, {"sky": SimpleNamespace(client=mock)}):
                out = await flow.run_flow(app,plan,reader,window="31.7",bounds=bounds,apply=True,timeout=.25)
            self.assertTrue(stop_info(out)["requires_user_resume"],out)
            self.assertFalse(out["attempted"])
            self.assertFalse(app.acted)
            self.assertNotIn(plan["reader"],json.dumps(out))
            mock.assert_called_with(plan["reader"],{"op":"stats"})

    async def test_pinned_press_needs_new_capture_and_bound_timestamp(self):
        start = table(1,button("Begin"))
        plan = self.plan([dict(action="press",label="Begin",expect="Finished")])
        app = self.app(start)
        app.window_pin = "example"
        result = await self.execute(app,plan)
        self.assertEqual(result["state"],"unbound_frame")
        self.assertFalse(app.acted)
        app = self.app(start,table(2,button("Finished")),table(3,button("Finished")))
        app.window_pin = "example"
        newest = app.session.ring.newest
        def stamped():
            f = newest()
            f.meta["captured"] = 4.0 if f.seq < 3 else 4.1
            return f
        app.session.ring.newest = stamped
        result = await self.execute(app,plan)
        self.assertTrue(result["effect_verified"],result)
        self.assertEqual(stamped().seq,3)
        self.assertEqual(len(app.acted),1)

    async def test_picker_rejects_unscoped_or_unsafe_paths_and_foreign_focus(self):
        from skyuse_background import WindowGuard, stop_info
        sender = dict(label="Room",role="button",box=[20,20,80,30])
        step = dict(action="attach",label="Attach",title="Open",open="Open",path=r"C:\test\readme.txt")
        with self.assertRaises(Refused):
            self.plan([step])
        for bad in (dict(open="Save"),dict(path=r"\\host\share\report.txt"),dict(path=r"C:\..\data.txt"),
                    dict(path=r"C:\tmp\go.lnk"),dict(path="C:\\file.txt:secret"),dict(path="C:\\a\\b.cmd")):
            with self.assertRaises(Refused):
                self.plan([{**step,**bad}],recipient=sender)
        self.plan([step],recipient=sender)
        guard = WindowGuard.__new__(WindowGuard)
        guard.foreground,guard.parent,guard.window = 2,2,"2.3"
        guard.expect_picker,guard.dialog = True,None
        with patch.object(flow.file_picker,"modal",return_value=None), \
             patch("skydive_pipeline.owned_dialog.process_id",return_value=8), \
             patch("skydive_pipeline.owned_dialog.modal",return_value=dict(state="owned_dialog",window="9.8")):
            guard.guard_focus(9)
            guard.guard_focus(2)
            with self.assertRaises(Refused):
                guard.guard_focus(7)
        self.assertTrue(stop_info(dict(steps=[dict(reason="stopped")]))["requires_user_resume"])

    async def test_post_upload_evidence_needs_new_link_same_recipient_and_message(self):
        step = dict(action="verify_delivery",file="Report.txt",message="Updated report",link="Download",
                    progress="Uploading",region=[10,65,240,135])
        binding = dict(label="Room 9",role="button",box=[20,20,80,30])
        plan = self.plan([step], recipient=binding)
        room = button("Room 9",x=20,y=20,w=80,h=30)
        file = dict(title="Report.txt",role="text",x=15,y=115,w=100,h=22)
        loading = dict(file,title="Uploading",y=142)
        written = dict(file,title="Updated report",y=80)
        link = dict(file,title="Download",role="link",y=146)
        first = table(3,room,file,loading)
        last = table(5,room,file,written,link)
        app = self.app(first,table(4,room,file,loading,written,link),last)
        result = await self.execute(app,plan)
        self.assertTrue(result["effect_verified"],result)
        self.assertFalse(result["attempted"] or app.acted)
        self.assertEqual((await self.execute(self.app(last),plan))["state"],"preexisting_result")
        other = table(5,dict(room,x=46),file,written,link)
        self.assertEqual((await self.execute(self.app(first,other),plan))["state"],"recipient_changed")
        for invalid in (dict(link,role="text"),dict(link,y=240),dict(link,enabled=False)):
            self.assertNotEqual(flow.delivery_state(table(4,file,written,invalid),step,step["region"]),"complete")


class Background(unittest.IsolatedAsyncioTestCase):
    async def test_only_new_unique_result_counts_after_delayed_render(self):
        before = table(1, button("Start"))
        app = App(before, None, before, table(2, button("Loading")), table(3, button("Ready")))
        out = await perform(app, Request("Start", "Ready"), lambda: None, apply=True)
        self.assertEqual(app.acted, [(["press #1"], before)])
        self.assertEqual(out["state"], "matched")
        self.assertTrue(out["effect_verified"] and out["new_frame"] and out["expected_visible"])

    async def test_wpf_caption_within_one_button_but_not_separate_status(self):
        for x, verified in [(33, True), (210, False)]:
            control = button("Ready", x=8, y=8, w=160, h=60)
            caption = dict(title="Ready", role="text", x=x, y=15, w=34, h=10)
            app = App(table(1, button("Start")), table(2, control, caption))
            result = await perform(app, Request("Start", "Ready"), lambda: None, apply=True)
            self.assertEqual(result["effect_verified"], verified)
            self.assertEqual(len(app.acted), 1)
            if not verified:
                self.assertEqual(result["state"], "ambiguous_result")

    async def test_preview_preexisting_and_ambiguous_result(self):
        old = table(1, button("Start"))
        req = Request("Start", "Ready")
        for app, apply, state in [
            (App(old, mode="dry-run"), False, "ready"),
            (App(table(1, button("Start"), button("Ready"))), True, "preexisting_result"),
            (App(old, table(2, button("Ready"), button("Ready"))), True, "ambiguous_result"),
        ]:
            out = await perform(app, req, lambda: None, apply=apply)
            self.assertEqual(out["state"], state)
            self.assertFalse(out["effect_verified"])
            self.assertEqual(len(app.acted), int(state == "ambiguous_result"))

    async def test_duplicate_disabled_unsafe_and_incomplete_targets(self):
        for items, code in [
            ([button("Start"), button("Start")], "ambiguous_target"),
            ([button("Start", enabled=False)], "disabled_target"),
            ([button("Start", help="Delete file")], "confirmation_required"),
            ([button("Start", source="text"), button("Other")], "target_missing"),
            ([dict(title="Start", role="password")], "unsupported_control"),
            ([button("Start")], "incomplete_controls"),
        ]:
            t = table(1, *items)
            t.truncated = code == "incomplete_controls"
            app = App(t)
            with self.subTest(code=code), self.assertRaisesRegex(Refused, code):
                await perform(app, Request("Start"), lambda: None, apply=True)
            self.assertEqual(app.acted, [])
        with self.assertRaisesRegex(Refused, "confirmation_required"):
            Request("Senden")

    async def test_text_must_match_same_field_without_content_in_receipt(self):
        field = dict(title="Topic", role="field", id="name", x=1, y=2, w=60, h=20)
        text = 'Café "17"'
        before = table(1, dict(field, value="Initial"), dict(title="Topic", role="text"))
        edited = dict(field, value="Initial" + text)
        app = App(before, table(2, dict(edited, id="different")), table(3, edited))
        out = await perform(app, Request("Topic", value=text, role="input"), lambda: None, apply=True)
        self.assertEqual(out["state"], "value_matched")
        self.assertTrue(out["effect_verified"])
        self.assertEqual(len(app.acted), 1)
        self.assertIs(app.session.elements.latest, app.frames[-1])
        self.assertEqual(app.session.elements.latest.frame_seq, 3)
        self.assertNotRegex(json.dumps(out), "Topic|Initial|Caf")

    async def test_same_name_selection_uses_frame_padding_scale_and_role_without_pointer(self):
        left = button("Option", x=8, y=44, w=15, h=20)
        right = button("Option", x=29, y=44, w=30, h=20)
        old = table(1, left, right)
        app = App(old, table(2, button("Selected")))
        frame = SimpleNamespace(seq=1, width=400, height=300, meta={"region": [-1508, 62, 800, 600]})
        app.session.ring = SimpleNamespace(newest=lambda: frame)
        req = Request("Option", "Selected", role="button", box=(50, 80, 60, 40))
        result = await perform(app, req, lambda: None, apply=True, bounds=(-1500, 70, 784, 584))
        self.assertTrue(result["effect_verified"])
        self.assertEqual(app.acted, [(["press #2"], old)])
        self.assertEqual(app.box, (29, 44, 30, 20))
        for seq, origin, reason in ((1, -1490, "target_changed"), (2, -1500, "unbound_frame")):
            stale = App(old)
            frame.seq = seq
            stale.session.ring = app.session.ring
            with self.assertRaisesRegex(Refused, reason):
                await perform(stale, req, lambda: None, apply=True, bounds=(origin, 70, 784, 584))
            self.assertFalse(stale.acted)
        with self.assertRaisesRegex(Refused, "invalid_box"):
            Request("Option", box=(50, 80, 60, 40))

    async def test_no_retry_on_disconnect_timeout_or_missing_evidence(self):
        before, later = table(1, button("Start")), table(2, button("Loading"))
        for app, goal, code in [
            (App(before, fail=True), "Ready", "interrupted"),
            (App(before, later), "Ready", "effect_timeout"),
            (App(before, later), None, "needs_observation"),
        ]:
            out = await perform(app, Request("Start", goal), lambda: None, apply=True, result_timeout=.033)
            self.assertEqual(out["state"], code)
            self.assertTrue(out["check_effect_before_retry"])
            self.assertFalse(out["effect_verified"])
            self.assertEqual(len(app.acted), 1)

    async def test_replaced_tree_is_rejected_by_both_selection_and_dispatch(self):
        before = table(1, button("Start"))
        changed = table(2, button("Another"))
        app = App(before)

        def swapped():
            if check.call_count == 3:
                app.session.elements.latest = changed

        check = Mock(side_effect=swapped)
        with self.assertRaisesRegex(Refused, "target_changed"):
            await perform(app, Request("Start"), check, apply=True)
        self.assertFalse(app.acted)
        try:
            from freefall.server.dispatch import SessionBrain
        except ModuleNotFoundError as e:
            self.skipTest(f"Companion dependency unavailable: {e.name}")
        frame = SimpleNamespace(seq=2, width=400, height=300)
        brain = SimpleNamespace(ring=SimpleNamespace(newest=lambda: frame),
                                elements=SimpleNamespace(wait_for=AsyncMock(return_value=changed)),
                                _dispatch=AsyncMock())
        with self.assertRaisesRegex(ValueError, "stale_target"):
            await SessionBrain.raw(brain, ["press #1"], observed_table=before)
        brain._dispatch.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
