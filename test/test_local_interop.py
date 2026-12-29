"""Synthetic owner, window, events and pixels. Never acquire a desktop or send input."""
import base64
from io import BytesIO
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from test_annotations import pt, scene
from test_transfer import engine_fixture
from skydive_pipeline.anchors import Anchors
from skydive_pipeline.command_updates import KINDS, Updates
from skydive_pipeline.local_interop import Calibration, LocalControl, Picture, input_action


class Host:
    region=(24,18,360,230)
    def __init__(self):
        self.state=dict(window="12.345",generation=3,bounds=[-125,20,600,400],frames=11,foreground=True)
        self.anchors=Anchors()
        self.engine=engine_fixture()
        self.actions=[]
        self.decisions=[]
        self.names=[]
        self.outcome="allowed"
        self.permission=True
        self.clock=500.
        self.index=0
        self.received=set()
        buf=BytesIO()
        img=Image.new("RGB",(360,230),"#111D37")
        d=ImageDraw.Draw(img)
        for x in range(0,360,16):
            d.line((x,0,x,230),fill="#F0FFFF",width=4)
        img.save(buf,format="JPEG",quality=90)
        self.jpeg=buf.getvalue()

    def observe(self, opts):
        if "after_frame" in opts:
            self.state["frames"]+=1
        ref=self.anchors.preview(self.state,self.region,self.jpeg)
        return dict(preview=dict(frame=self.state["frames"],region=opts["region"],**ref),
                    _preview_jpeg=base64.b64encode(self.jpeg).decode("ascii"))

    def run(self, step):
        self.engine.validate(step)
        if "point" in step:
            preview=self.anchors.reference(self.state,step)
            preview.verify(self.jpeg,step)
        self.actions.append(step)
        return dict(steps=[dict(applied=True,action=step["action"])])

    def approve(self, intent):
        self.decisions.append(intent)
        return self.permission

    def control(self, access="control"):
        ctl=LocalControl(state=lambda:self.state,observe=self.observe,run=self.run,
                         validate=self.engine.validate,anchors=self.anchors,region=self.region,
                         access=access,safety=lambda uid,frame,cmd:self.outcome,approve=self.approve,
                         label=lambda frame,cmd:"Example",calibration=Calibration(120,50),clock=lambda:self.clock)
        self.picture=ctl.capture(origin=pt(40,30))
        self.ctl=ctl
        return ctl

    def event(self, kind, **kwargs):
        self.index+=1
        self.received.add(kind)
        cmd=dict(type=kind,**kwargs)
        return dict(op="ready",command_id=f"u{self.index}",command=cmd,
                    input_video_capture_ntp_ms=self.picture.stamp_ms)

    def send(self, kind, **kwargs):
        result=self.ctl.update(self.event(kind,**kwargs))
        if isinstance(result,Picture):
            self.picture=result
        return result

    def review(self, kind, **kwargs):
        result=self.send(kind,**kwargs)
        assert result["status"]=="host_approval_required"
        return result["command_id"]


class InteropTests(unittest.TestCase):
    def setUp(self):
        self.host=Host()
        self.ctl=self.host.control()
        self.addCleanup(self.ctl.close)

    def test_all_event_kinds_on_local_owner(self):
        h,c=self.host,self.ctl
        for kind,body,action in [
            ("move",dict(relative=pt(-20,30),speed="deliberate"),"move"),
            ("click",dict(x=41,y=42,button="middle"),"middle"),
            ("drag",{"from":pt(40,40),"to":pt(190,150),"points":[pt(64,68),pt(120,132)],"ms":350},"drag"),
            ("scroll",dict(x=60,y=90,dx=100,dy=0),"hwheel"),
            ("press",dict(key="tab"),"key"),
            ("hold",dict(key=["a","s"],ms=60),"hold"),
            ("hotkey",dict(name="ctrl+l"),"key"),
            ("text",dict(text="Neutral"),"type")]:
            uid=h.review(kind,**body)
            self.assertEqual(len(h.actions),len(h.decisions))
            result=c.commit(uid)
            self.assertEqual(result["action"],action)
            self.assertEqual(h.actions[-1]["action"],action)
            self.assertNotIn("anchor",h.decisions[-1].action)
            self.assertIn("requires_fresh_picture",result)
            h.picture=c.capture(origin=pt(40,30))
        self.assertEqual(h.actions[0]["point"],[20,60])
        self.assertEqual(h.actions[3]["ticks"],2)
        for shape in scene():
            shape=shape.copy()
            h.send(shape.pop("type"),**shape)
        h.send("ink",tool="pen3",gesture="stroke",points=[pt(10,20),pt(96,90)])
        self.assertIsNotNone(c.layer().image.getbbox())
        h.send("clearAnnotations")
        self.assertIsNone(c.layer().image.getbbox())
        h.send("canvas",action="open",canvasID="test",size=dict(width=160,height=80))
        self.assertEqual(len(h.send("canvasList")),2)
        c.tasks.add("one","Example")
        c.tasks.add("two","Second")
        h.send("activate",taskID="one")
        h.send("finish",taskID="one")
        h.send("dismiss",taskID="two")
        self.assertEqual([r["state"] for r in c.tasks.list()],["finished","dismissed"])
        h.send("sleep",ms=0)
        h.send("inspect")
        previous=h.picture.frame
        h.send("wait",ms=125)
        self.assertEqual(h.picture.frame,previous+1)
        c.tasks.add("three","Active")
        h.send("activate",taskID="three")
        h.review("press",key="tab")
        self.assertEqual(h.send("confirm")["status"],"host_approval_required")
        self.assertEqual(h.send("cancelConfirmation")["status"],"cancelled")
        h.send("release")
        self.assertEqual(h.send("stop")["status"],"stopped")
        with h.control():
            self.assertEqual(h.send("hangup")["status"],"closed")
        self.assertEqual(len(KINDS),33)
        self.assertEqual(h.received,KINDS)
        self.assertEqual(len(h.actions),8)

    def test_local_delivery_timing_uses_first_independent_read(self):
        h,c=self.host,self.ctl
        self.assertIsNone(c.last_delivery)
        def delayed(step):
            h.clock+=.042
            result=h.run(step)
            h.state["frames"]+=2
            return result
        c._run=delayed
        uid=h.review("text",text="private example")
        h.clock+=.081
        c.commit(uid)
        receipt=c.last_delivery
        self.assertEqual((receipt.generation,receipt.review_frame,receipt.input_frame),(3,11,14))
        self.assertEqual((receipt.review_ms,receipt.execution_ms),(81.,42.))
        self.assertNotIn("private",repr(receipt))
        self.assertIsNone(receipt.observed_frame)
        self.assertIsNone(receipt.observation_ms)
        h.clock+=.012
        picture=c.capture()
        observed=c.last_delivery
        self.assertEqual(observed.observed_frame,picture.frame)
        self.assertEqual(observed.observation_ms,12.)
        h.clock+=.040
        c.capture(after=picture.frame)
        self.assertIs(c.last_delivery,observed)
        c.close()
        self.assertIsNone(c.last_delivery)

    def test_next_picture_is_strictly_after_delivery_not_only_review(self):
        h,c=self.host,self.ctl
        old=h.picture.frame
        def delayed(step):
            result=h.run(step)
            h.state["frames"]=old+15
            result["steps"][0]["input_frame"]=old+13
            return result
        c._run=delayed
        receipt=c.commit(h.review("text",text="Long example"))
        self.assertEqual((receipt["frame"],receipt["input_frame"]),(old,old+13))
        observed=[]
        def stale(opts):
            observed.append(opts["after_frame"])
            data=h.observe(opts)
            data["preview"]["frame"]=old+13
            return data
        c._observe=stale
        with self.assertRaisesRegex(ValueError,"invalid_frame"):
            c.capture(after=old)
        with self.assertRaisesRegex(ValueError,"invalid_frame"):
            c.capture()
        self.assertEqual(observed,[old+13,old+13])
        c._observe=h.observe
        fresh=c.capture(after=receipt["input_frame"])
        self.assertGreater(fresh.frame,old+13)
        self.assertEqual(len(h.actions),1)

    def test_legacy_and_uncertain_runs_do_not_accept_early_frames(self):
        for mode in ("missing","error","future","invalid"):
            h=Host()
            with self.subTest(mode=mode),h.control() as c:
                def run(step):
                    result=h.run(step)
                    h.state["frames"]+=9
                    if mode=="error":
                        raise RuntimeError("interrupted_delivery")
                    if mode!="missing":
                        result["steps"][0]["input_frame"]=999 if mode=="future" else True
                    return result
                c._run=run
                uid=h.review("click",x=30,y=60,button="left")
                if mode=="missing":
                    receipt=c.commit(uid)
                    self.assertEqual(receipt["input_frame"],h.state["frames"])
                else:
                    with self.assertRaisesRegex(RuntimeError,"interrupted_delivery|invalid_input_boundary"):
                        c.commit(uid)
                latest=h.state["frames"]
                c._observe=Mock(side_effect=h.observe)
                self.assertGreater(c.capture().frame,latest)
                self.assertEqual(c._observe.call_args.args[0]["after_frame"],latest)
                self.assertEqual(len(h.actions),1)

    def test_portable_review_marks_delivery_after_keyboard_returns(self):
        from contextlib import nullcontext
        from skyportable import Desktop
        from skydive_pipeline.input_review import Stop
        frame=[17]
        host=SimpleNamespace(window=SimpleNamespace(token="window"),task=Mock(),
                             check=Mock(),stats=lambda:dict(frames=frame[0]),
                             dll=SimpleNamespace(read=lambda:SimpleNamespace(frame=frame[0])),
                             guard=Mock())
        host.guard.arm.side_effect=nullcontext
        host.guard.keyboard.side_effect=lambda *_:frame.__setitem__(0,frame[0]+5)
        with Stop().scope(lambda:100.,200.,lambda:True):
            receipt=Desktop.run(host,[dict(action="key",key="tab")],True)
        self.assertEqual(receipt["steps"][0]["input_frame"],22)
        self.assertEqual(host.guard.keyboard.call_count,1)

    def test_remote_confirmation_never_spends(self):
        h=self.host
        uid=h.review("click",x=27,y=61,button="left")
        h.send("confirm")
        self.assertFalse(h.actions)
        h.permission=False
        with self.assertRaisesRegex(ValueError,"approval_missing"):
            self.ctl.commit(uid)
        self.assertFalse(h.actions)
        h.permission=True
        with self.assertRaises(ValueError):
            self.ctl.commit(uid)
        uid=h.review("click",x=27,y=61,button="left")
        h.outcome="cancelled"
        with self.assertRaisesRegex(ValueError,"not_allowed"):
            self.ctl.commit(uid)
        self.assertFalse(h.actions)

    def test_key_review_needs_new_matching_pixels_and_does_not_extend_deadline(self):
        h,c=self.host,self.ctl
        uid=h.review("text",text="Example")
        changed=BytesIO()
        Image.new("RGB",(360,230),"#ABCDEF").save(changed,"JPEG")
        h.jpeg=changed.getvalue()
        with self.assertRaisesRegex(ValueError,"changed_keyboard_picture"):
            c.commit(uid)
        with self.assertRaisesRegex(ValueError,"expired"):
            c.commit(uid)
        h.picture=c.capture()
        uid=h.review("hold",key="a",ms=120)
        c._observe=lambda opts:dict(timed_out=True)
        with self.assertRaisesRegex(ValueError,"picture_unavailable"):
            c.commit(uid)
        c._observe=h.observe
        h.picture=c.capture()
        uid=h.review("press",key="tab")
        def late(options):
            h.clock+=46
            return h.observe(options)
        c._observe=late
        with self.assertRaisesRegex(ValueError,"expired"):
            c.commit(uid)
        self.assertEqual(h.actions,[])

    def test_task_pause_finish_and_waiting_do_not_revert_to_standalone(self):
        h,c=self.host,self.ctl
        c.tasks.add("example","Example")
        for state in ("queued","paused","finished"):
            if state!="queued":
                h.send("activate",taskID="example")
                if state=="paused":
                    c.tasks.pause("example")
                else:
                    h.send("finish",taskID="example")
            with self.assertRaisesRegex(ValueError,"task_not_active"):
                h.review("press",key="tab")
        self.assertFalse(h.actions)

    def test_read_only_no_grant_and_no_forged_decision(self):
        h=self.host
        with h.control("observe") as c:
            h.send("box",origin=pt(1,1),size=dict(width=60,height=40))
            with self.assertRaises(ValueError):
                h.send("press",key="a")
            with self.assertRaises(ValueError):
                c.update(dict(h.event("text",text="A"),safety_outcome="allowed"))
            self.assertEqual(h.actions,[])

    def test_single_use_and_stale_capture(self):
        h,c=self.host,self.ctl
        rec=h.event("press",character="ö")
        c.update(rec)
        c.commit(rec["command_id"])
        with self.assertRaisesRegex(ValueError,"expired_picture"):
            c.update(h.event("inspect"))
        h.picture=c.capture()
        with self.assertRaisesRegex(ValueError,"stale_capture"):
            c.update(rec)
        rec["input_video_capture_ntp_ms"]=h.picture.stamp_ms
        with self.assertRaisesRegex(ValueError,"replayed"):
            c.update(rec)
        uid=h.review("press",key="tab")
        h.anchors.last_preview=None
        with self.assertRaisesRegex(ValueError,"replaced_picture"):
            c.commit(uid)
        h.picture=c.capture()
        h.clock+=46
        with self.assertRaisesRegex(ValueError,"expired_picture"):
            h.send("inspect")
        self.assertEqual(len(h.actions),1)

    def test_stop_after_review_and_no_retry_on_failure(self):
        h=self.host
        uid=h.review("click",x=16,y=20,button="right")
        h.state["generation"]=4
        with self.assertRaisesRegex(ValueError,"window_changed"):
            self.ctl.commit(uid)
        self.assertFalse(h.actions)
        h.state["generation"]=3
        uid=h.review("press",key="tab")
        self.ctl._run=Mock(return_value=dict(error="interrupted"))
        with self.assertRaisesRegex(RuntimeError,"check_effect"):
            self.ctl.commit(uid)
        with self.assertRaises(ValueError):
            self.ctl.commit(uid)
        self.ctl._run.assert_called_once()

    def test_begin_delta_ready_and_cancel(self):
        h,c=self.host,self.ctl
        stamp=h.picture.stamp_ms
        head=dict(command_id="compose",input_video_capture_ntp_ms=stamp)
        c.update(dict(head,op="begin",command=dict(type="text",text="a")))
        c.update(dict(head,op="delta",append="b"))
        self.assertFalse(h.actions)
        c.update(dict(head,op="ready"))
        c.commit("compose")
        self.assertEqual(h.actions,[dict(action="type",text="ab")])
        self.assertNotIn("ab",repr(h.decisions))
        h.picture=c.capture()
        uid=h.review("click",x=16,y=18,button="left")
        c.update(dict(op="cancelled",command_id=uid,input_video_capture_ntp_ms=h.picture.stamp_ms))
        with self.assertRaises(ValueError):
            c.commit(uid)
        self.assertEqual(len(h.actions),1)

    def test_data_limits_and_coordinate_calibration(self):
        size=(360,230)
        for bad in (dict(type="press",key="x+y"),dict(type="move",relative=pt(1,3)),
                    dict(type="scroll",x=16,y=50,dx=0,dy=1),
                    dict(type="scroll",x=16,y=50,dx=1,dy=120),
                    dict(type="click",button="left",absolute=pt(-1,27)),
                    dict(type="text",text="A\nB"),dict(type="hold",key="a",ms=4000)):
            with self.assertRaises(ValueError):
                input_action(bad,size,Calibration(120,120),"Example")
        for value in (float("nan"), ["X"*8193], True, {"bad":object()}):
            with self.assertRaises(ValueError):
                Updates().push(self.host.event("text",text=value),self.host.picture.stamp_ms)
        self.ctl.interrupt()
        with self.assertRaisesRegex(ValueError,"stopped"):
            self.host.send("press",key="tab")

    def test_approval_may_not_swap_picture_even_if_callback_handles_error(self):
        h,c=self.host,self.ctl
        uid=h.review("press",key="tab")
        def faulty_review(_):
            with self.assertRaisesRegex(ValueError,"reentrant_control"):
                c.capture()
            return True
        c._approve=faulty_review
        with self.assertRaisesRegex(ValueError,"stopped"):
            c.commit(uid)
        self.assertFalse(h.actions)
        with self.assertRaisesRegex(ValueError,"stopped"):
            c.capture()

    def test_bad_thread_cannot_spend_or_discard_owner_review(self):
        h,c=self.host,self.ctl
        uid=h.review("press",key="tab")
        errors=[]
        def wrong_thread():
            try:
                c.commit(uid)
            except ValueError as exc:
                errors.append(str(exc))
        thread=threading.Thread(target=wrong_thread)
        thread.start()
        thread.join(2)
        self.assertEqual(errors,["wrong_owner"])
        self.assertEqual(h.actions,[])
        c.commit(uid)
        self.assertEqual(len(h.actions),1)

    def test_malformed_receipt_is_uncertain_and_never_replayed(self):
        h,c=self.host,self.ctl
        uid=h.review("press",key="tab")
        c._run=Mock(return_value={"steps":[None]})
        with self.assertRaisesRegex(RuntimeError,"check_effect"):
            c.commit(uid)
        with self.assertRaisesRegex(ValueError,"expired_picture"):
            c.commit(uid)
        c._run.assert_called_once()

    def test_owner_bindings_without_session_start(self):
        h=self.host
        import skyportable
        desktop=skyportable.Desktop.__new__(skyportable.Desktop)
        desktop.task=SimpleNamespace(anchors=h.anchors)
        desktop.stats=lambda:h.state
        desktop.access,desktop.token="control","fixture"
        def invoke(name,opts):
            self.assertEqual(opts["session"],"fixture")
            return h.observe(opts) if name=="observe" else h.run(opts["plan"][0])
        desktop.invoke=invoke
        with desktop.local_control(h.region,safety=lambda *_:"allowed",approve=h.approve) as c:
            picture=c.capture()
            c.update(dict(op="ready",command_id="t",input_video_capture_ntp_ms=picture.stamp_ms,
                          command=dict(type="press",key="tab")))
            c.commit("t")
            desktop.task=None
            with self.assertRaises(ValueError):
                c.capture()
        self.assertEqual(h.actions,[dict(action="key",key="tab")])

    @unittest.skipUnless(sys.platform=="win32","Windows session owner")
    def test_windows_owner_no_native_session(self):
        h=self.host
        import sky
        controller=sky.Session.__new__(sky.Session)
        controller.done,controller.stopped=threading.Event(),threading.Event()
        controller.event,controller.access=1,"control"
        def fake(request):
            return h.observe(request) if request["op"]=="observe" else h.run(request["plan"][0])
        controller.dispatch=fake
        with patch.object(sky.engine,"task",SimpleNamespace(anchors=h.anchors)), \
                patch.object(sky.engine,"native",return_value=dict(binding="3.12.17.345.89")), \
                patch.object(sky,"dll",SimpleNamespace(sky_watch=lambda _:0)), \
                patch.object(sky,"native",return_value=h.state):
            with controller.local_control(h.region,safety=lambda *_:"allowed",approve=h.approve) as c:
                picture=c.capture()
                c.update(dict(op="ready",command_id="t",input_video_capture_ntp_ms=picture.stamp_ms,
                              command=dict(type="press",key="tab")))
                c.commit("t")
                controller.stopped.set()
                with self.assertRaises(RuntimeError):
                    c.capture()
        self.assertEqual(h.actions,[dict(action="key",key="tab")])


if __name__=="__main__":
    unittest.main()
