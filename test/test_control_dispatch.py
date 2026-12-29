"""Follow the real Windows owner and engine, replacing the device boundary only."""
from contextlib import contextmanager
import base64
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from test_local_interop import Host,pt
from skydive_pipeline.config import Settings
from skydive_pipeline.local_interop import Calibration
from skydive_pipeline.task import Task
from skydive_pipeline import input_review


@unittest.skipUnless(sys.platform=="win32","Windows session owner")
class DispatchTests(unittest.TestCase):
    @contextmanager
    def fixture(self, desktop=None):
        import sky
        h=Host()
        e=h.engine
        h.calls,h.sent,h.compare=[],[],0
        h.key_field="3.37.38.42.85"
        h.key_sink=[]
        h.change_after=None
        h.state.update(window="37.42",timed_pointer=True,dpi=144)
        e.task=Task("Test the synthetic buttons",Settings.model_construct())
        e.task.cursor_speed="balanced"
        e.U.GetDoubleClickTime.return_value=300
        e.U.GetSystemMetrics.return_value=4
        h.last=(28,24)
        if desktop is not None:
            desktop.attach(h)
        def native(command,**fields):
            h.calls.append(command)
            if command=="wait":
                h.state["frames"]+=1
                return dict(h.state)
            if command=="stats":
                return dict(h.state)
            if command=="key_recipient":
                return dict(binding=h.key_field)
            if command=="keyboard":
                self.assertEqual(e._reviewed_field.get(),h.key_field)
                h.key_sink.append(fields)
                if desktop is not None:
                    desktop.keyboard(fields)
                return dict(input_frame=h.state["frames"])
            if command=="vision":
                if desktop is not None:
                    desktop.pin(fields)
                return dict(box=list(h.region),frame=h.state["frames"],
                            jpeg=base64.b64encode(h.jpeg).decode("ascii"))
            if command=="compare":
                h.compare+=1
                if desktop is not None:
                    return desktop.compare(fields)
                return dict(change=.9 if h.change_after and h.compare>=h.change_after else 0.,
                            contrast=43,frame=h.state["frames"])
            if command=="motion_origin":
                return dict(local=list(h.last))
            if command=="send":
                h.last=(fields["x"],fields["y"])
                h.sent.append((fields["kind"],h.last,fields.get("ticks")))
                if desktop is not None:
                    desktop.point(fields)
                if getattr(h,"interrupt_on",None)==fields["kind"]:
                    h.ctl.interrupt()
                return dict(frame=h.state["frames"],input_frame=h.state["frames"])
            if command in ("arm","disarm","forget"):
                return {}
            raise AssertionError(f"unplanned native operation {command}")
        e.native=native
        # Construct only the Python facade. No Session.__init__, open, reserve,
        # UI, worker, pipe, OS process, model, input or capture is called.
        owner=sky.Session.__new__(sky.Session)
        owner.event,owner.access=1,"control"
        owner.done,owner.stopped=threading.Event(),threading.Event()
        with patch.multiple(sky,engine=e,native=native,request=e.request,dll=e.dll), \
                patch.object(e.owned_dialog,"annotate",side_effect=lambda state:state):
            with owner.local_control(h.region,safety=lambda *_:"allowed",label=desktop.label if desktop is not None else lambda *_:"Example",
                                     approve=h.approve,calibration=Calibration(120,50)) as c:
                h.ctl=c
                h.picture=c.capture()
                yield h,c

    def test_hover_review_starts_after_the_last_move(self):
        # A capture can advance several times while the pointer is in flight.
        # Only the last confirmed sample can bound the follow-up observation.
        with self.fixture() as (h,c):
            original=h.engine.native
            fences=[]
            def observed(op,**fields):
                result=original(op,**fields)
                if op=="send":
                    h.state["frames"]+=1
                if op=="stats" and fields.get("after_move"):
                    self.assertEqual((fields["x"],fields["y"]),h.last)
                    fences.append(len(h.sent))
                    result["input_frame"]=result["frames"]
                return result
            h.engine.native=observed
            start=h.picture.frame
            receipt=c.commit(h.review("move",x=206,y=89,speed="balanced"))
            self.assertGreater(len(h.sent),1)
            self.assertEqual(fences,[len(h.sent)])
            self.assertTrue(all(kind=="move" for kind,_,_ in h.sent))
            self.assertEqual(receipt["input_frame"],start+len(h.sent))
            picture=c.capture(after=start)
            self.assertGreater(picture.frame,receipt["input_frame"])
            self.assertEqual(c.last_delivery.observed_frame,picture.frame)

    def test_scoped_preview_glide_and_single_click(self):
        with self.fixture() as (h,c):
            uid=h.review("click",x=206,y=89,button="left")
            self.assertFalse(h.sent)
            result=c.commit(uid)
            self.assertEqual(result["status"],"dispatched")
            self.assertEqual(h.sent[-1][:2],("click",(230,107)))
            self.assertGreater(len(h.sent),2)
            self.assertTrue(all(k=="move" for k,_,_ in h.sent[:-1]))
            self.assertEqual(h.compare,2)
            self.assertEqual(h.calls.count("disarm"),1)
            self.assertEqual(h.engine.task.performed,1)
            self.assertEqual(h.engine.task.decisions,0)
            h.picture=c.capture(after=h.picture.frame)
            c.commit(h.review("scroll",x=202,y=82,dx=-100,dy=0))
            self.assertEqual(h.sent[-1],("hwheel",(226,100),-2))

    def test_preview_route_and_single_release(self):
        with self.fixture() as (h,c):
            uid=h.review("drag",**{"from":pt(48,52),"to":pt(275,137),
                                   "points":[pt(114,96),pt(188,82)],"ms":270})
            c.commit(uid)
            events=[(kind,p) for kind,p,_ in h.sent]
            start=events.index(("down",(72,70)))
            a=events.index(("move",(138,114)))
            b=events.index(("move",(212,100)))
            self.assertLess(start,a)
            self.assertLess(a,b)
            self.assertEqual(events[-1],("up",(299,155)))
            self.assertEqual(sum(name=="up" for name,_ in events),1)
            self.assertEqual(h.calls.count("disarm"),1)

    def test_changed_target_during_approach_never_clicks_or_retries(self):
        with self.fixture() as (h,c):
            h.change_after=2
            uid=h.review("click",x=206,y=89,button="middle")
            with self.assertRaisesRegex(RuntimeError,"check_effect"):
                c.commit(uid)
            self.assertGreater(len(h.sent),0)
            self.assertTrue(all(k=="move" for k,_,_ in h.sent))
            self.assertEqual(h.calls.count("disarm"),1)
            with self.assertRaisesRegex(ValueError,"expired"):
                c.commit(uid)
            self.assertEqual(h.calls.count("arm"),1)

    def test_key_review_compares_same_picture_and_field_and_clears_receiver(self):
        with self.fixture() as (h,c):
            uid=h.review("press",key="tab")
            h.key_field="3.37.39.42.85"
            with self.assertRaisesRegex(ValueError,"Tastaturziel"):
                c.commit(uid)
            self.assertNotIn("arm",h.calls)
            self.assertFalse(h.key_sink)
            self.assertIsNone(h.engine._reviewed_field.get())
            h.picture=c.capture()
            result=c.commit(h.review("text",text="Fixture"))
            self.assertEqual(h.key_sink,[dict(text="Fixture")])
            self.assertEqual(result["status"],"dispatched")
            self.assertIsNone(h.engine._reviewed_field.get())
            self.assertNotIn(h.key_field,repr(h.decisions)+repr(result))

    def test_changed_layout_cancels_the_same_window_field_and_thread(self):
        with self.fixture() as (h,c):
            h.key_field="3.37.38.42.85.1031"
            uid=h.review("hotkey",name="Ctrl+A")
            h.key_field="3.37.38.42.85.1033"
            with self.assertRaisesRegex(ValueError,"Tastaturziel"):
                c.commit(uid)
            self.assertFalse(h.key_sink)
            self.assertNotIn("arm",h.calls)
            h.picture=c.capture()
            c.commit(h.review("hotkey",name="Ctrl+A"))
            self.assertEqual(h.key_sink,[dict(codes=[17,65])])
            self.assertNotIn(h.key_field,repr(h.decisions))

    def test_key_receipt_is_injected_only_into_native_input(self):
        h=Host()
        engine=h.engine
        calls=[]
        def answer(data):
            calls.append(json.loads(data))
            return '{"binding":"3.37.38.42.85"}' if calls[-1]["cmd"]=="key_recipient" else '{}'
        engine.dll.sky_call.side_effect=answer
        with self.assertRaisesRegex(RuntimeError,"fixture"):
            with engine.review_keys():
                engine.native("stats")
                engine.native("keyboard",codes=[9])
                engine.native("chord",codes=[])
                raise RuntimeError("fixture")
        engine.native("keyboard",codes=[9])
        self.assertEqual([req["cmd"] for req in calls if "reviewed_field" in req],
                         ["keyboard","chord"])
        self.assertIsNone(engine._reviewed_field.get())

    def test_interruption_mid_flight_and_before_held_drag(self):
        for kind in ("move","down"):
            with self.subTest(stage=kind), self.fixture() as (h,c):
                h.interrupt_on=kind
                uid=h.review("click",x=206,y=89,button="left") if kind=="move" else h.review(
                    "drag",**{"from":pt(48,52),"to":pt(275,137),"ms":270})
                with self.assertRaisesRegex(RuntimeError,"check_effect"):
                    c.commit(uid)
                self.assertEqual(h.sent[-1][0],kind)
                self.assertEqual(h.calls.count("disarm"),1)
                self.assertFalse(input_review.active())
                with self.assertRaisesRegex(ValueError,"stopped"):
                    c.capture()

    def test_singles_separated_only_for_same_recipient_and_double_stays_atomic(self):
        with self.fixture() as (h,c):
            e=h.engine
            now=[25.]
            def advance(when, check):
                check()
                now[0]=when
            with patch.object(e,"clock",side_effect=lambda:now[0]), \
                    patch.object(e.clef_vision,"wait_until",side_effect=advance) as waiting:
                for index,(button,x) in enumerate([("left",60),("left",60),("left",200),
                                                    ("right",200),("double",200)]):
                    if index:
                        h.picture=c.capture(after=h.picture.frame)
                    c.commit(h.review("click",x=x,y=88,button=button,speed="fast"))
                self.assertEqual(waiting.call_count,1)
                self.assertAlmostEqual(now[0],25.316)
                self.assertEqual([x[0] for x in h.sent],["click","click","click","right","double"])

    def test_reviewed_click_wait_rechecks_target_before_dispatch(self):
        with self.fixture() as (h,c):
            for attempt in range(2):
                uid=h.review("click",x=206,y=89,button="left",speed="fast")
                if attempt:
                    def changed(_,check):
                        h.change_after=h.compare+1
                        check()
                    with patch.object(h.engine.clef_vision,"wait_until",side_effect=changed), \
                            self.assertRaisesRegex(RuntimeError,"check_effect"):
                        c.commit(uid)
                else:
                    c.commit(uid)
                    h.picture=c.capture(after=h.picture.frame)
            self.assertEqual(len(h.sent),1)

    def test_expiry_before_first_move(self):
        with self.fixture() as (h,c):
            uid=h.review("click",x=206,y=89,button="left",speed=1)
            with self.assertRaisesRegex(RuntimeError,"check_effect"):
                c.commit(uid)
            self.assertEqual(h.sent,[])
            self.assertEqual(h.calls.count("disarm"),1)

    def test_interruption_during_text_stays_local_to_one_call(self):
        owner=Host()
        e=owner.engine
        stop=input_review.Stop()
        received=[]
        e.K.CreateEventW.return_value=311
        e.K.SetEvent.return_value=1
        def fake(raw):
            envelope=json.loads(raw)
            if envelope["cmd"]=="key_recipient":
                return '{"binding":"3.37.38.42.85"}'
            received.append(envelope)
            if "review_stop" in envelope:
                worker=threading.Thread(target=stop.set)
                worker.start()
                worker.join(1)
                self.assertFalse(worker.is_alive())
                e.K.SetEvent.assert_called_once_with(311)
                e.K.CloseHandle.assert_not_called()
                return '{"error":"cancelled"}'
            return '{}'
        e.dll.sky_call.side_effect=fake
        with self.assertRaisesRegex(RuntimeError,"cancelled"):
            with e.review_keys(), stop.scope(lambda:1,20,lambda:True):
                e.native("keyboard",text="Fixture")
        e.K.CreateEventW.assert_called_once_with(None,True,False,None)
        e.K.CloseHandle.assert_called_once_with(311)
        stop.set()
        e.K.SetEvent.assert_called_once()
        e.native("keyboard",text="Other")
        self.assertEqual(received[0]["review_stop"],311)
        self.assertNotIn("review_stop",received[1])
        self.assertNotIn("reviewed_field",received[1])
        self.assertFalse(input_review.active())


if __name__=="__main__":
    unittest.main()
