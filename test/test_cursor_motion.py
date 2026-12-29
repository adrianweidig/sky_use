"""Synthetic timestamps and guarded fake adapters. No desktop sessions or real events."""
import ctypes as C
import math
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.cursor_motion import DragPath, Flight, duration, fraction, spring, validate_speed, move_sink
from skydive_pipeline.frames import VideoStream
from skydive_pipeline.pointer import Pointer
from portable_input import Guard, validate


class Clock:
    def __init__(self):
        self.now=200.
        self.lag=0.

    def sleep(self, seconds):
        self.now+=seconds+self.lag
        self.lag=0.


class MotionTests(unittest.TestCase):
    def test_owner_preset_and_precedence(self):
        from skydive_pipeline.cursor_motion import preset
        import skytools
        options=skytools.specs["start"][1]["properties"]["cursor_speed"]["enum"]
        self.assertEqual(list(map(preset,options)),["deliberate","balanced","fast"])
        for bad in (None,True,42,"default",[],{}):
            with self.assertRaises(ValueError):
                preset(bad)
        from test_transfer import engine_fixture
        engine=engine_fixture()
        engine.task=SimpleNamespace(cursor_speed="fast")
        engine.native=Mock(return_value={"local":[10,20]})
        state={"dpi":96,"timed_pointer":True}
        self.assertEqual(engine.pointer_approach(state,(110,20),{},None),0)
        self.assertGreater(engine.pointer_approach(state,(110,20),{"speed":"balanced"},None),1)

    @unittest.skipUnless(sys.platform=="win32","Windows CLI")
    def test_command_line_speed_without_session(self):
        import sky
        for value in ("deliberate","balanced","fast"):
            argv=["skyuse","start","10.2","--goal","Fixture","--cursor-speed",value]
            with patch.object(sky,"start",return_value={}) as start, patch.object(sys,"argv",argv):
                sky.main()
                self.assertEqual(start.call_args.kwargs["cursor_speed"],value)
                self.assertFalse(start.call_args.args[1])

    def test_preview_scales_and_checks_route_neighborhood(self):
        from skydive_pipeline.preview_target import Preview, ChangedTarget
        from io import BytesIO
        from PIL import Image,ImageDraw
        def jpeg(changed=False):
            output=BytesIO()
            img=Image.new("RGB",(300,150),"#ffffff")
            drawing=ImageDraw.Draw(img)
            for x in (20,265):
                drawing.rectangle((x,50,x+16,75),fill="#002255")
            if changed:drawing.rectangle((130,45,165,80),fill="#444455")
            img.save(output,"JPEG")
            return output.getvalue()
        preview=Preview(dict(window="3.1",generation=4,bounds=[0,0,800,400]),[10,20,600,300],jpeg())
        step=dict(action="drag",point=[22,65],to=[267,65],waypoints=[[150,60]])
        self.assertEqual(preview.verify(jpeg(),step),((55,151),(545,151)))
        self.assertEqual(preview.route_points,((311,141),))
        with self.assertRaises(ChangedTarget):
            preview.verify(jpeg(True),step)

    def test_rates_and_dpi(self):
        for preset, rate in [("balanced",5200), ("deliberate",2600)]:
            self.assertAlmostEqual(duration(600,preset),600/rate,places=8)
            self.assertLess(duration(1200,preset),2*duration(600,preset))
            self.assertAlmostEqual(duration(1200,preset,local=False),1200/rate,places=8)
            self.assertEqual(Flight.plan((0,0),(960,720),dpi=192,speed=preset).seconds,
                             duration(600,preset))
        self.assertEqual(duration(600,"fast"),0)
        self.assertEqual(duration(600,5201),0)
        self.assertAlmostEqual(duration(600,6000,drag=True),.1)
        self.assertEqual(duration(500,1000),.5)
        self.assertEqual(Flight.plan((0,0),(300,150),reduced=True).seconds,0)
        self.assertGreater(Flight.plan((0,0),(300,150),drag=True,reduced=True).seconds,0)

    def test_validation(self):
        for speed in [True,None,-1,0,float("inf"),float("nan"),10**500,"auto",""]:
            with self.subTest(speed=str(speed)[:10]), self.assertRaises(ValueError):
                validate_speed(dict(action="move",speed=speed))
        for opts in [dict(duration_ms=40),dict(via="color"),dict(follow_ms=50)]:
            with self.assertRaises(ValueError):
                validate_speed(dict(action="move",speed=10,**opts))
        with self.assertRaises(ValueError):
            Flight.plan((0,0),(400,300),speed=1,drag=True)
        for action in ("move","drag","click","right","wheel","double"):
            step=dict(action=action,target="Demo",speed="balanced")
            if action=="drag":step["to"]=[14,27]
            if action=="wheel":step["ticks"]=-1
            validate(step)

    def test_curves_and_endpoints(self):
        self.assertAlmostEqual(fraction(.5),.5)
        self.assertAlmostEqual(fraction(.5,tracking=True),(1-4.5*math.exp(-3.5))/(1-8*math.exp(-7)))
        self.assertEqual(spring(4.,2.,32.,0),(4.,2.))
        self.assertEqual(spring(4.,2.,32.,.5),(0.,0.))
        pos,vel=spring(4.,2.,32.,.04)
        self.assertAlmostEqual(spring(pos,vel,32.,.06)[0],spring(4.,2.,32.,.1)[0])
        for end in [(0,0),(1,0),(1,1),(90,13),(-230,-17),(3840,2160),(0,100)]:
            for preset in ("balanced","deliberate","fast",440):
                plan=Flight.plan((0,0),end,speed=preset)
                frames=list(plan.samples())
                if end==(0,0):
                    self.assertEqual(frames,[])
                    continue
                self.assertEqual(frames[-1],(plan.seconds,end))
                self.assertEqual(len(set(p for _,p in frames)),len(frames))
                self.assertTrue(all(math.dist((0,0),a)<math.dist((0,0),b)
                                    for (_,a),(_,b) in zip(frames,frames[1:])))

    def test_deadlines_no_bursts_on_late_tick_and_takeover(self):
        clock=Clock()
        plan=Flight.plan((0,0),(600,0),speed=3000)
        sent=[]
        def record(x,y):
            sent.append((clock.now-200,x,y))
            if len(sent)==1:clock.lag=.08
        self.assertEqual(plan.play(record,lambda:None,clock=lambda:clock.now,sleep=clock.sleep),len(sent))
        self.assertEqual(sent[-1][1:],(600,0))
        self.assertAlmostEqual(sent[-1][0],.2)
        self.assertLess(len(sent),20)
        self.assertGreater(sent[1][1],200)
        sent.clear()
        def stop():
            if sent:raise RuntimeError("takeover")
        with self.assertRaisesRegex(RuntimeError,"takeover"):
            plan.play(record,stop,clock=lambda:clock.now,sleep=clock.sleep)
        self.assertEqual(len(sent),1)

    def test_drag_route_and_clock(self):
        bounds=(450,300)
        route=[[120,30],[120,180],[340,180]]
        step=dict(action="drag",target="Demo",to=[380,210],waypoints=route,duration_ms=600)
        validate(step)
        plan=DragPath.plan((10,20),step["to"],bounds=bounds,waypoints=route,duration_ms=600)
        clock,events=Clock(),[]
        def send(x,y):
            events.append((x,y))
            if len(events)==2:clock.lag=.18
        plan.play(send,lambda:None,clock=lambda:clock.now,sleep=clock.sleep)
        self.assertAlmostEqual(clock.now,200.6)
        self.assertEqual(events[-1],(380,210))
        self.assertEqual([p for p in events if list(p) in route],list(map(tuple,route)))
        for points in ([[451,10]], [[-1,4]], [[20,True]], [[30,40]]*33, [[10,20]]):
            with self.assertRaises(ValueError):
                DragPath.plan((10,20),(90,100),bounds=bounds,waypoints=points)
        for bad in (dict(action="click"),dict(via="color"),dict(waypoints=[[0,1.2]])):
            with self.assertRaises(ValueError):
                validate_speed(dict(step,**bad))
        clock.lag=3
        with self.assertRaises(RuntimeError):
            plan.play(send,lambda:None,clock=lambda:clock.now,sleep=clock.sleep)

    def test_typed_motion_never_retries(self):
        fallback,indicator=Mock(),Mock()
        def send(gen,x,y,out):
            self.assertEqual(gen,7)
            out[:]=(x-200,y+100)
            return 1 if x==14 else -1
        dll=SimpleNamespace(sky_move_sample=Mock(side_effect=send))
        sink=move_sink(dll,dict(generation=7,motion_samples=True),fallback,indicator)
        sink(14,86)
        indicator.pointer.show.assert_called_once_with("move",(-186,186))
        with self.assertRaises(RuntimeError):
            sink(20,25)
        indicator.pointer.clear.assert_called_once()
        fallback.assert_not_called()
        self.assertIs(move_sink(dll,{},fallback,None),fallback)

    def test_portable_drag_no_device(self):
        guard=object.__new__(Guard)
        guard.lock=threading.RLock()
        guard.armed=True
        guard.target=SimpleNamespace(bounds=(-100,10,500,400))
        guard.pointer=(-60,50)
        guard.pressed=set()
        guard.cursor=None
        guard.check=Mock()
        guard.io=Mock()
        guard.io.hit.return_value=True
        guard.delay=lambda ms: __import__("time").sleep(ms/1000)
        with self.assertRaisesRegex(RuntimeError,"changed"):
            guard.mouse(dict(action="click"),[50,50],recheck=Mock(side_effect=RuntimeError("changed")))
        guard.io.button.assert_not_called()
        guard.mouse(dict(action="drag",duration_ms=80,to=[320,200]),[40,40])
        self.assertGreater(guard.io.motion.call_count,2)
        self.assertEqual(guard.io.motion.call_args.args,(220,210,True))
        self.assertEqual(guard.io.button.call_count,2)
        self.assertEqual(guard.pressed,set())
        with self.assertRaises(ValueError):
            guard.mouse(dict(action="drag",to=[500,20]),[40,40])
        self.assertEqual(guard.io.button.call_count,2)

    @patch.dict(os.environ,SKYUSE_CURSOR="1",SKYUSE_REDUCED_MOTION="0")
    def test_cursor_tracks_only_acknowledged_points(self):
        pointer=Pointer()
        pointer.show("move",(5,9),at=1.)
        pointer.show("move",(33,12),at=1.008)
        self.assertEqual(pointer.last.trail[0][:2],(-28,-3))
        x,y,image=pointer.frame((33,12),True,144,1.016)
        self.assertEqual((x+image.width//2,y+image.height//2),(33,12))
        self.assertIsNone(pointer.frame((34,12),True,144,1.017))
        self.assertIsNone(pointer.last)
        pointer.show("move",(102,100),at=1.020)
        self.assertEqual(pointer.last.trail,())

    @unittest.skipUnless(sys.platform=="win32","Windows input dispatch")
    def test_engine_click_rechecks_before_press(self):
        import engine as e
        events=[]
        state=dict(window="10.2",bounds=[0,0,320,160],generation=1,frames=1,foreground=True,
                   timed_pointer=True,dpi=96)
        user,kernel=Mock(),Mock()
        user.GetWindowThreadProcessId.side_effect=lambda h,p:setattr(p._obj,"value",2)
        kernel.QueryFullProcessImageNameW.side_effect=lambda h,f,b,n:setattr(b,"value","demo.exe") or 1
        changed=False
        def fake(cmd,**opts):
            if cmd=="stats":return dict(state)
            if cmd=="motion_origin":return dict(local=[10,20])
            if cmd=="send":
                events.append((opts["kind"],opts["x"],opts["y"]))
                return dict(input_frame=3)
            if cmd=="compare":
                return dict(frame=2,change=int(changed and bool(events)),contrast=67)
            raise AssertionError(cmd)
        with patch.multiple(e,U=user,K=kernel,native=fake,notice=Mock(),
                            dll=SimpleNamespace(sky_watch=lambda _:0),
                            locate=lambda s:((290,125),{})):
            step=dict(action="click",target="Demo",speed="balanced")
            e.validate(step)
            e.execute_step(step,False)
            self.assertFalse(events)
            e.execute_step(step,True)
            self.assertGreater(len(events),2)
            self.assertEqual(events[-2:],[("move",290,125),("click",290,125)])
            events.clear()
            changed=True
            with self.assertRaises(ValueError):
                e.execute_step(step,True)
            self.assertTrue(events)
            self.assertTrue(all(row[0]=="move" for row in events))


class VideoTests(unittest.TestCase):
    def test_frame_skip_and_fail_closed(self):
        states=iter([(1,1),(0,0),(5,2),(6,3),(-1,0)])
        def read(generation,after,*args):
            seq,route=next(states)
            ptr,n,age,path=args[-4:]
            if seq>0:
                C.memset(ptr,seq,n)
                path._obj.value=route
                age._obj.value=1.5
            return seq
        stream=VideoStream(SimpleNamespace(sky_region_nv12=read),2,(10,20,48,32),(24,16))
        buf=stream.next()
        self.assertTrue(buf.readonly)
        self.assertEqual((len(buf),buf[0],stream.path),(576,1,"d3d"))
        self.assertIsNone(stream.next())
        stream.next()
        self.assertEqual((stream.skipped,stream.path,buf[0]),(3,"gpu_scale_cpu_nv12",5))
        stream.next()
        self.assertEqual(stream.path,"software")
        with self.assertRaises(RuntimeError):stream.next()
        self.assertEqual(bytes(buf),bytes(len(buf)))
        with self.assertRaises(RuntimeError):stream.next()

    def test_invalid_video_crops(self):
        for size in [(5,6),(8,9),(100,12),(True,2)]:
            with self.assertRaises(ValueError):
                VideoStream(None,1,(0,0,32,32),size)


if __name__=="__main__":
    unittest.main()
