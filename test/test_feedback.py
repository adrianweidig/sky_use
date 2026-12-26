"""Neutral post-input receipts. No screen, key injection, services or model access."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import test_adapters
from test_region_preview import PreviewBoundary, REGION, WINDOW, SESSION
from portable_stream import Feed
from skyportable import Desktop
from skydive_pipeline import feedback
from skydive_pipeline.task import Task


ARGS = dict(session=SESSION, apply=True, plan=[dict(action="click", via="uia", target="Öffnen")],
            preview_region=REGION, watch_region=[50,34,32,18])


class View:
    def __init__(self, dll, generation, region, size):
        self.size = size
        self.frame = 2
        self.pixels = bytearray(size[0] * size[1] * 4)

    def next(self):
        self.frame += 1
        if self.frame > 4:
            # Mutate the same buffer as the Windows subscriber.
            self.pixels[0:64] = bytes([255] * 64)
        return self.pixels


class Boundary(PreviewBoundary):
    def native(self, cmd, **args):
        reply = super().native(cmd, **args)
        if cmd in ("vision","stats") and self.captures:
            reply["frame" if cmd=="vision" else "frames"] = 5
        return reply


class Receipts(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = test_adapters.Adapters()
        self.addCleanup(fixture.doCleanups)
        with patch.object(test_adapters, "DesktopBoundary", Boundary):
            fixture.setUp()
        self.d = fixture.desktop
        self.d.start(window=WINDOW, goal="Check a neutral widget")
        self.factory = self.enterContext(patch("skydive_pipeline.frames.RegionStream", side_effect=View))

    def rpc(self, **args):
        params=dict(name="skyuse_run",arguments=dict(ARGS, **args))
        result=self.fixture.rpc(dict(jsonrpc="2.0", id=17, method="tools/call", params=params))["result"]
        blocks=result["content"]
        self.assertNotIn(self.d.jpeg[:40],blocks[0]["text"])
        return json.loads(blocks[0]["text"]), blocks[1:]

    def test_old_session_fails_closed_instead_of_ignoring_the_requested_receipt(self):
        def old_worker(token, req):
            if req["op"]!="run":
                raise ValueError("Unbekannter Sitzungsbefehl.")
            return self.d.engine.run(req["plan"],True)
        with patch.object(self.d,"client",side_effect=old_worker):
            data,pictures=self.rpc()
        self.assertIn("Unbekannter",data["error"])
        self.assertFalse(pictures)
        self.assertFalse(self.d.input)

    def test_codex_skips_old_frame_and_returns_one_cropped_image(self):
        data, pictures = self.rpc()
        self.assertEqual(len(self.d.input),1)
        self.assertEqual(self.factory.call_args.args[2:],(ARGS["watch_region"],(32,18)))
        self.assertEqual(data["feedback"]["after_frame"],3)
        self.assertEqual(data["feedback"]["sampled_frame"],5)
        self.assertEqual(data["feedback"]["state"],"changed")
        self.assertEqual(data["preview"]["frame"],5)
        self.assertRegex(data["preview"]["anchor"],r"^[0-9a-f]{16}$")
        self.assertEqual(pictures,[dict(type="image", mimeType="image/jpeg", data=self.d.jpeg)])

    def timeline(self, levels, *, advance=0, stop=False):
        # Reuse a single native buffer. None is a read timeout, not a frame.
        elapsed = [0]
        samples = iter(levels)
        class Frames(View):
            def next(view):
                elapsed[0] += 20
                level = next(samples, None)
                if level is None:
                    return None
                view.frame += 1
                if stop and view.frame == 5:
                    self.d.interrupted = True
                view.pixels[:] = bytes([level])*len(view.pixels)
                return view.pixels
        self.enterContext(patch.object(feedback,"clock",side_effect=lambda:elapsed[0]/1000))
        get_preview = self.d.engine.preview
        def capture(region):
            reply = get_preview(region)
            reply["preview"]["frame"] = self.frames.frame + advance
            return reply
        def fresh(*args):
            self.frames = Frames(*args)
            return self.frames
        self.factory.side_effect = fresh
        self.enterContext(patch.object(self.d.engine, "preview", side_effect=capture))

    def test_settle_waits_past_intermediate_value_and_reused_buffers(self):
        self.timeline([0,60,60,201,201,201,201])
        receipt, images = self.rpc(settle_ms=55)
        self.assertEqual(receipt["feedback"]["state"],"changed",receipt)
        self.assertEqual(receipt["feedback"]["sampled_frame"],9)
        self.assertEqual(receipt["feedback"]["quiet_ms"],60.)
        self.assertEqual(len(images),1)
        self.assertEqual(len(self.d.input),1)

    def test_settle_requires_fresh_frames_and_a_change_that_did_not_revert(self):
        for levels, state in (([0],"timeout"),([0,140],"unstable"),([0]*9,"unstable"),
                              ([0,101,0,0,0,0,0],"unstable"),([0,20,30,40,50,60,70],"unstable")):
            with self.subTest(levels=levels):
                self.timeline(levels)
                receipt, images = self.rpc(settle_ms=55,preview_timeout_ms=130)
                self.assertEqual(receipt["feedback"]["state"],state,receipt)
                self.assertEqual(receipt["steps"][0]["applied"],True)
                self.assertTrue(receipt["check_effect_before_retry"])
                self.assertFalse(images)
                self.assertNotIn("preview",receipt)
        self.assertEqual(len(self.d.input),5)
        self.assertFalse(self.d.captures)

    def test_settle_discards_newer_jpeg_if_value_changes_during_encoding(self):
        self.timeline([0,60,60,60,60,180], advance=1)
        receipt, images = self.rpc(settle_ms=55,preview_timeout_ms=150)
        self.assertEqual(receipt["feedback"]["state"],"unstable",receipt)
        self.assertEqual(len(self.d.input),1)
        self.assertEqual(len(self.d.captures),1)
        self.assertFalse(images)
        self.assertNotIn("preview",receipt)

    def test_settle_manual_stop_keeps_receipt_no_picture_or_retry(self):
        self.timeline([0,61,61,61,61], stop=True)
        receipt, images = self.rpc(settle_ms=55)
        self.assertTrue(receipt["requires_user_resume"])
        self.assertEqual(receipt["code"],"manual_stop")
        self.assertEqual(len(self.d.input),1)
        self.assertFalse(images)

    def test_settle_hermes_accepts_quiet_result_with_one_more_frame(self):
        self.timeline([0,63,63,63,63,63],advance=1)
        handler=self.fixture.registry["skyuse_run"]["handler"]
        response=handler(dict(ARGS,settle_ms=55))
        self.assertTrue(response["_multimodal"])
        self.assertEqual(len(self.d.input),1)
        self.assertEqual(len(self.d.captures),1)

    def test_settle_requires_explicit_crop_and_new_worker(self):
        for bad in (True,0,-1,501,2.1,400):
            self.assertIn("error",self.rpc(settle_ms=bad)[0])
        for op in ("run","run_feedback","run_guarded"):
            with self.assertRaises((ValueError,RuntimeError)):
                self.d.engine.request(dict(ARGS,op=op,settle_ms=35))
        for extra in ({},dict(goal_region=REGION)):
            self.assertIn("error", self.fixture.codex("run",session=SESSION,plan=ARGS["plan"],
                          settle_ms=35,apply=True,**extra))
        def legacy(token, req):
            self.assertEqual(req["op"],"run_settled")
            raise ValueError("Unbekannter Sitzungsbefehl")
        with patch.object(self.d,"client",side_effect=legacy):
            self.assertIn("Unbekannter",self.rpc(settle_ms=50)[0]["error"])
        self.assertFalse(self.d.input)
        self.factory.assert_not_called()

    def test_color_name_limits_match_visible_descriptions(self):
        from portable_input import validate as portable_validate
        for length in (41,200):
            name="a"*length
            step=dict(target=name,action="click",via="color",colors={name:"#fedcba"})
            self.d.engine.validate(step)
            portable_validate(step)
        for name in ("", "  ", "a"*201, 5):
            with self.assertRaisesRegex((ValueError,RuntimeError),"200"):
                self.d.engine.validate(dict(step,colors={name:"#fedcba"}))

    def test_hermes_mixed_blocks_and_opt_in(self):
        handler=self.fixture.registry["skyuse_run"]["handler"]
        a=handler(ARGS)
        self.assertTrue(a["_multimodal"])
        self.assertEqual(a["content"][1]["image_url"]["url"],"data:image/jpeg;base64,"+self.d.jpeg)
        self.assertNotIn(self.d.jpeg[:40],a["text_summary"])
        text=handler(dict(session=SESSION,plan=ARGS["plan"],apply=False))
        self.assertNotIn("preview",json.loads(text))
        self.assertEqual(len(self.d.input),1)
        self.assertEqual(len(self.d.captures),1)

    def test_goal_only_requires_existing_label_and_separate_box_before_input(self):
        opts = dict(session=SESSION,apply=True,plan=ARGS["plan"],goal_region=REGION)
        for bad in (opts, dict(ARGS,goal_region=REGION),dict(opts,preview_timeout_ms=300),
                    dict(opts,goal_region=[0,0,-1,22]), dict(opts,apply=False)):
            self.assertIn("error", self.fixture.codex("run",**bad))
        self.assertFalse(self.d.input)
        self.assertFalse(self.d.captures)

    def test_verify_goal_on_newer_frame_no_image_or_extra_input(self):
        opts = dict(session=SESSION,apply=True,plan=ARGS["plan"],goal_region=REGION)
        self.d.start(window=WINDOW,goal="Check a visible caption",success_label="Done")
        original=self.d.engine.native
        def native(cmd,**args):
            data=original(cmd,**args)
            if self.d.input and cmd=="stats":
                data["frames"]=4
            if self.d.input and cmd=="controls":
                self.assertEqual(args["region"],REGION)
                data["targets"]=[dict(label="Done",role="text",box=[42,33,65,21])]
            return data
        self.d.engine.native=native
        self.d.engine.live.wait=lambda *a, **k: dict(frame=4)
        data=self.fixture.codex("run",**opts)
        self.assertEqual(data["feedback"]["state"],"matched")
        self.assertEqual(data["verification"],dict(matched=True,matches=1,source="controls",frame=4,status="verified"))
        self.assertTrue(data["goal_reached"])
        self.assertNotIn("preview",data)
        self.assertNotIn("Done",json.dumps(data))
        self.assertEqual(len(self.d.input),1)
        self.assertFalse(self.d.captures)
        self.factory.assert_not_called()

    def test_goal_miss_duplicate_stale_and_interruption_keep_input_receipt(self):
        self.d.start(window=WINDOW,goal="Check a caption",success_label="Done")
        opts=dict(session=SESSION,apply=True,plan=ARGS["plan"],goal_region=REGION)
        handler=self.fixture.registry["skyuse_run"]["handler"]
        original=self.d.engine.native
        def native(cmd,**args):
            data=original(cmd,**args)
            if cmd=="stats":
                data["frames"]=current
            return data
        self.d.engine.native=native
        for expected,count,frame in (("not_found",0,4),("ambiguous",2,4),("unavailable",1,3),
                                     ("timeout",0,0),("unavailable",1,4)):
            current=3
            before=len(self.d.input)
            def observed(*args,**kwargs):
                nonlocal current
                current=max(current,frame)
                if expected=="unavailable" and frame>3:self.d.foreground=False
                return dict(timed_out=not frame,stream=self.d.engine.describe(),_preview_jpeg="forbidden")
            with patch.object(self.d.engine,"observe",side_effect=observed), \
                    patch.object(self.d.engine,"verify_goal",return_value=dict(matches=count,matched=count==1,
                                 frame=frame,source="ocr",sensitive="forbidden")):
                reply=handler(opts)
            self.d.foreground=True
            self.assertNotIn("forbidden",reply)
            data=json.loads(reply)
            self.assertEqual(data["feedback"]["state"],expected)
            self.assertTrue(data["check_effect_before_retry"])
            self.assertEqual(len(self.d.input),before+1)
            self.assertEqual(len(data["steps"]),1)
            self.assertNotIn("preview",data)
        self.assertFalse(self.d.captures)

    def test_malformed_options_cannot_send_any_input(self):
        for bad in (dict(apply=False), dict(plan=[dict(action="focus",window=WINDOW), *ARGS["plan"]]),
                    dict(preview_region=[0,0,640,480]),dict(preview_region=[0,0,640,481]),
                    dict(preview_region=[32,24,True,72]),dict(preview_region=[0,0,-1,50]),
                    dict(watch_region=[48,18,14,12]), dict(watch_region=[0,0,8]),
                    dict(preview_timeout_ms=True), dict(preview_timeout_ms=2001),
                    dict(plan=[dict(action="wait_change")])):
            with self.subTest(bad=bad):
                data,pictures=self.rpc(**bad)
                self.assertIn("error", data)
                self.assertFalse(pictures)
        data = self.fixture.codex("run",session=SESSION,plan=ARGS["plan"],apply=True,preview_timeout_ms=1)
        self.assertIn("error",data)
        self.assertFalse(self.d.input)
        self.factory.assert_not_called()

    def test_lost_focus_and_failed_baseline_block_input(self):
        self.d.foreground=False
        self.assertIn("error",self.rpc()[0])
        self.factory.assert_not_called()
        self.d.foreground=True
        self.factory.side_effect=lambda *a:Mock(next=Mock(return_value=None))
        self.assertIn("error",self.rpc()[0])
        self.assertFalse(self.d.input)

    def test_late_critical_request_prevents_even_first_click_and_capture(self):
        data,pictures=self.rpc(plan=[*ARGS["plan"], dict(action="click",target="Delete")])
        self.assertEqual(data["code"],"confirmation_required")
        self.assertTrue(data["preflight"])
        self.assertFalse(data["preview_only"] or data["check_effect_before_retry"])
        self.assertEqual(data["critical_steps"],[dict(step=2,effect="delete")])
        self.assertFalse(data["steps"] or self.d.input)
        self.factory.assert_not_called()
        self.assertFalse(pictures)
        self.assertFalse(self.d.captures)

    def test_post_click_stop_focus_or_geometry_change_keeps_receipt_only(self):
        for key,value in (("foreground",False),("interrupted",True),("window","120.23"),
                          ("bounds",[0,0,630,480])):
            old=getattr(self.d,key)
            self.d.after_capture=lambda:setattr(self.d,key,value)
            data,pictures=self.rpc()
            self.assertTrue(data["steps"][0]["applied"])
            self.assertEqual(data["feedback"]["state"],"unavailable")
            self.assertTrue(data["check_effect_before_retry"])
            self.assertTrue(data["stopped"])
            self.assertNotIn("focus_step",data)
            self.assertNotIn("preview",data)
            self.assertFalse(pictures)
            setattr(self.d,key,old)
            self.d.captures.clear()
        self.assertEqual(len(self.d.input),4)

    def test_old_jpeg_discarded(self):
        original=self.d.engine.preview
        def stale(region):
            result=original(region)
            result["preview"]["frame"]=4
            return result
        with patch.object(self.d.engine,"preview",side_effect=stale):
            data, pictures=self.rpc()
        self.assertFalse(pictures)
        self.assertEqual(data["feedback"]["state"],"unavailable")
        self.assertEqual(len(self.d.input),1)

    def test_quiet_stream_and_unchanged_receipt(self):
        for mode in ("timeout","unchanged"):
            class Still(View):
                def next(self):
                    if self.frame==2 or mode=="unchanged" and self.frame==3:
                        return super().next()
                    return None
            self.factory.side_effect=Still
            with patch.object(feedback,"clock",side_effect=[0,.001,.012,.013]):
                data,pictures=self.rpc(preview_timeout_ms=10)
            self.assertEqual(data["feedback"]["state"],mode)
            self.assertTrue(data["check_effect_before_retry"])
            self.assertEqual(len(pictures),int(mode=="unchanged"))
        self.assertEqual(len(self.d.input),2)


class GoalReceipts(unittest.TestCase):
    legacy = dict(matched=True, matches=1, source="ocr", frame=4)

    def receipt(self, proof, *, timed_out=False, head=3, reported=4, latest=4):
        live = dict(window=WINDOW, generation=2, bounds=[0, 0, 640, 480], foreground=True, frames=3)
        step = dict(applied=True, action="click", input_frame=3)
        send = Mock(return_value=dict(steps=[step], stream=live.copy()))
        check = Mock(return_value=dict(verification=proof, timed_out=timed_out,
                                       stream=dict(live, frames=reported)))
        state = Mock(side_effect=[live, dict(live, frames=head), dict(live, frames=latest)])
        task = Task("Check a caption", None, success_label="Done")
        result = task.receipt(feedback.run_with_feedback(
            dict(apply=True, plan=ARGS["plan"], goal_region=REGION),
            Mock(sky_watch=Mock(return_value=0)), state, send, None, check_goal=check))
        send.assert_called_once_with(ARGS["plan"], True)
        check.assert_called_once_with(dict(verify_goal=True, region=REGION, after_frame=3, timeout_ms=900))
        self.assertEqual(result["steps"], [step])
        self.assertNotIn("forbidden", json.dumps(result))
        self.assertEqual(task.completed, result.get("goal_reached", False))
        if not task.completed:
            self.assertTrue(result["check_effect_before_retry"])
        return result

    def test_fresh_uncertainty_keeps_only_known_reasons_and_never_replays(self):
        for count, reason, state in ((1, "low_confidence", "uncertain"), (2, "ambiguous", "ambiguous"),
                                     (0, "incomplete", "uncertain"), (1, "forbidden", "uncertain"),
                                     (1, {"detail": "forbidden"}, "uncertain")):
            with self.subTest(reason=reason):
                proof = dict(self.legacy, matched=False, matches=count, status="uncertain")
                result = self.receipt(dict(proof, reason=reason, label="forbidden", diagnostic="forbidden"))
                if reason in ("low_confidence", "ambiguous", "incomplete"):
                    proof["reason"] = reason
                self.assertEqual(result["verification"], proof)
                self.assertEqual(result["feedback"]["state"], state)
                self.assertNotIn("goal_reached", result)

    def test_miss_and_legacy_success_keep_their_shape(self):
        miss = dict(self.legacy, matched=False, matches=0, status="not_observed")
        result = self.receipt(miss)
        self.assertEqual(result["verification"], miss)
        self.assertEqual(result["feedback"]["state"], "not_found")
        self.assertNotIn("goal_reached", result)
        result = self.receipt(dict(self.legacy, label="forbidden"))
        self.assertEqual(result["verification"], self.legacy)
        self.assertTrue(result["goal_reached"])

    def test_timeout_contradictions_and_out_of_range_frames_keep_only_input(self):
        proof = dict(self.legacy, status="verified")
        for fields, timing in ((dict(status="uncertain"), {}), (dict(matched=False), {}),
                               (dict(status="not_observed", matched=False), {}), (dict(status=None), {}),
                               (dict(reason="forbidden"), {}), (dict(matches=True), {}),
                               (dict(source="forbidden"), {}), (dict(frame=3), {}), (dict(frame=5), {}),
                               ({}, dict(head=5, reported=5, latest=5)), ({}, dict(reported=5)),
                               ({}, dict(timed_out=True))):
            with self.subTest(fields=fields, timing=timing):
                result = self.receipt(dict(proof, **fields), **timing)
                state = "timeout" if timing.get("timed_out") else "unavailable"
                self.assertEqual(result["feedback"]["state"], state)
                self.assertNotIn("verification", result)
                self.assertNotIn("goal_reached", result)


class PortableFeedback(unittest.TestCase):
    def test_preview_identifies_manual_only_steps_before_grounding(self):
        with Desktop() as app:
            plan = [dict(action="click",target="Purchase private"),dict(action="key",key="enter")]
            data = app.run(plan,False)
            self.assertEqual(data["code"],"manual_action_required")
            self.assertEqual(data["critical_steps"],[dict(step=1,effect="pay"),dict(step=2,effect="send")])
            self.assertTrue(data["preview_only"])
            self.assertFalse(data["steps"])
            self.assertNotIn("private",json.dumps(data))
            actual = app.run([dict(action="key",key="a"),*plan],True)
            self.assertTrue(actual["preflight"])
            self.assertFalse(actual["steps"] or actual["preview_only"])
            self.assertEqual(actual["critical_steps"],[dict(step=2,effect="pay"),dict(step=3,effect="send")])

    def test_sparse_grid_uses_only_requested_bytes_including_the_last_pixel(self):
        from portable_stream import Frame
        raw = bytes((i*37+7)%256 for i in range(120*71*4))
        f = Frame(2, 0., (120, 71), raw)
        self.assertEqual(f.sample((0,0,120,71),(120,71)),raw)
        roi = f.sample((12,7,108,64), (36,16))
        expected = b"".join(raw[i:i+4] for y in range(9,71,4) for x in range(13,120,3)
                            for i in [4*(y*120+x)])
        self.assertEqual(roi, expected)
        with self.assertRaises(ValueError):
            f.sample((13,7,108,64),(36,16))

    def test_repaint_before_action_returns_does_not_require_a_second_redraw(self):
        from test_portable_lifetime import Lifetime
        fixture=Lifetime()
        with patch("skyportable.lease",return_value=None), Desktop() as app:
            app.driver=fixture.driver()
            app.start("1.2","Check a synthetic repaint")
            def sent(*args):
                app.dll.push(bytes([121])*20*20*4)
                return {"steps":[{"applied":True,"input_frame":1}],"stream":app.stats()}
            opts=dict(ARGS,session=app.token,preview_region=[1,1,18,18],watch_region=[8,8,8,8])
            with patch.object(app,"run",side_effect=sent) as run:
                data=app.dispatch("run",opts)
            self.assertEqual(data["feedback"]["state"],"changed")
            self.assertEqual(data["preview"]["frame"],2)
            self.assertEqual(run.call_count,1)

    def test_portable_stream_waits_for_change_in_subarea(self):
        # Exercise the portable dispatch, feed and JPEG path without a display.
        from test_portable_lifetime import Lifetime
        from portable_stream import View as PortableView
        fixture=Lifetime()
        with patch("skyportable.lease",return_value=None), Desktop() as app:
            app.driver=fixture.driver()
            app.start("1.2","Observe a small synthetic area")
            old=PortableView.next
            def deliver(view):
                if view.frame==1:
                    image=bytearray(20*20*4)
                    for y in range(10,14):
                        image[(20*y+10)*4:(20*y+14)*4]=b"\x7f"*16
                    app.dll.push(image)
                return old(view)
            def sent(*args):
                return {"steps":[{"applied":True}],"stream":app.stats()}
            opts=dict(ARGS,session=app.token,preview_region=[1,1,18,18],watch_region=[8,8,8,8])
            with patch.object(app,"run",side_effect=sent) as run, patch.object(PortableView,"next",deliver):
                data=app.dispatch("run",opts)
            self.assertEqual(data["feedback"]["state"],"changed")
            self.assertEqual(data["preview"]["frame"],2)
            self.assertEqual(data["preview"]["region"],opts["preview_region"])
            self.assertTrue(data["_preview_jpeg"])
            run.assert_called_once()

if __name__=="__main__":unittest.main()
