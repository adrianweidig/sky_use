"""Cross the real vision, geometry and pointer paths with synthetic screens only."""
import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from benchmark_window_flow import Fixture,artifact,pixels,window,visual,layout
from skydive_pipeline.cursor_motion import DragPath,Flight,glide
from skydive_pipeline.pointer import Pointer


class Response(unittest.TestCase):
    def test_exact_reviews_use_new_reads_and_keep_both_guards(self):
        f=Fixture(4,3,size=(640,384))
        with f.offline(),patch.object(window,"clock",lambda:f.now):
            flow=window.WindowFlow(f,f.head,f.plan)
            match=flow.find("green")
            self.assertIs(type(match.review_pixels),bytes)
            with patch.object(window.ImageChops,"difference",side_effect=AssertionError):
                self.assertEqual(flow.verify(match),1)
                self.assertEqual(f.reads,2)
                f.age_ms=15
                with self.assertRaisesRegex(ValueError,"Veraltetes"):
                    flow.verify(match)
                f.age_ms=1
                f.head=dict(f.head,foreground=False)
                with self.assertRaisesRegex(ValueError,"Fenster oder Bildstrom"):
                    flow.verify(match)

    def test_one_bit_in_reused_buffer_still_checks_the_target(self):
        for channel in range(3):
            f=Fixture(4,3,size=(640,384))
            with f.offline():
                flow=window.WindowFlow(f,f.head,f.plan)
                match=flow.find("green")
                x,y=pixels.center(match.box)
                f.screens[0][0][4*(y*f.size[0]+x)+channel]^=1
                with self.assertRaisesRegex(ValueError,"Bildziel"):
                    flow.verify(match)
                self.assertFalse(f.receipts)

    def test_fused_mask_byte_only_is_normalized_and_last_pixel_counts(self):
        f=Fixture(4,3,size=(640,384))
        f.layout_path="d3d11_fused"
        buf,mask=f.screens[0]
        buf[3::4]=mask.tobytes()
        with f.offline():
            flow=window.WindowFlow(f,f.head,f.plan)
            match=flow.find("green")
            self.assertEqual(buf[3::4],mask.tobytes())
            buf[3::4]=b"\xff"*(len(buf)//4)
            self.assertIs(flow.capture(review=match)[0],match.image)
            buf[-2]^=1
            self.assertIsNot(flow.capture(review=match)[0],match.image)

    def test_explicit_reduced_motion_preserves_held_routes(self):
        f=Fixture(4,3)
        with patch.dict("os.environ",{"SKYUSE_REDUCED_MOTION":"1"}),f.offline():
            self.assertTrue(Pointer().reduced)
            self.assertEqual(Flight.plan((0,0),(1400,0)).seconds,0)
            self.assertGreater(Flight.plan((0,0),(1400,0),drag=True).seconds,0)
            path=DragPath.plan((8,8),(60,60),bounds=(100,100),waypoints=[[8,60]])
            self.assertTrue(all(part.seconds>0 for part in path.segments))
            f.run()
            self.assertEqual(f.steps,[(0.,f.dest)])
            self.assertEqual(f.reads,5)

    def test_stalled_clock_resumes_at_current_position_and_never_bursts(self):
        f=Fixture(2,2)
        def resume(delay):
            f.now+=delay
            if not f.steps:
                f.now+=.092
        with f.offline(),patch.object(visual,"sleep",resume):
            f.run()
        plan=visual._flight(f.start,f.dest,144,"balanced",None)
        self.assertEqual(f.steps[0][1],plan.at(f.steps[0][0]))
        self.assertLess(len(f.steps),13)
        self.assertEqual(f.steps[-1][1],f.dest)
        self.assertTrue(all(a[0]<b[0] for a,b in zip(f.steps,f.steps[1:])))

    def test_only_exactly_unchanged_crops_can_reuse_a_signature(self):
        im=artifact(3,3,"start",(630,390))
        after=im.copy()
        boxes=layout.detect(im)
        x,y=pixels.center(boxes[0])
        a,b,c=after.getpixel((x,y))
        after.putpixel((x,y),(a+1,b,c))
        equal=set()
        self.assertEqual(layout.items(after,boxes,im,unchanged=equal),[])
        self.assertEqual(equal,set(boxes[1:]))
        # A change away from the fast rejection sample must still be detected.
        original=layout.signature(im,boxes[1])
        modified=original.copy()
        modified.putpixel((30,15),(239,26,68))
        self.assertFalse(layout.similar(original,modified))
        self.assertTrue(layout.similar(original,original.copy()))

    def test_smooth_start_cruise_landing_and_real_deadline(self):
        for speed in ("balanced","deliberate"):
            for dpi in (96,120,144,192,384):
                plan=Flight.plan((6,-4),(3279,1527),speed=speed,dpi=dpi)
                events=list(plan.samples())
                self.assertEqual(events[-1],(plan.seconds,plan.target))
                self.assertEqual(len(events),len({p for t,p in events}))
                limit=math.dist(plan.origin,plan.target)*plan.tick/plan.seconds*4/3+math.sqrt(2)
                previous=plan.origin
                for _,position in events:
                    self.assertLessEqual(math.dist(previous,position),limit)
                    previous=position
        for i in range(1001):
            t=i/1000
            self.assertAlmostEqual(glide(t),1-glide(1-t),places=11)
        self.assertAlmostEqual(glide(.25),1/6)
        self.assertAlmostEqual(glide(.75),5/6)
        self.assertAlmostEqual(glide(0),0)
        self.assertAlmostEqual(glide(1),1)
        self.assertLess(glide(.01),.00003)
        self.assertGreater(glide(.99),.99997)
        points=list(visual.trajectory((0,0),(1400,0),budget=.07))
        self.assertAlmostEqual(points[-1][0],.05)
        self.assertEqual(points[-1][1],(1400,0))
        with self.assertRaises(RuntimeError):
            list(visual.trajectory((0,0),(1400,0),budget=0.))

    def test_real_choice_geometry_and_confirmed_receipt(self):
        for cols,rows in ((2,2),(4,3),(6,6),(9,9)):
            f=Fixture(cols,rows)
            with self.subTest(items=cols*rows),f.offline():
                result=f.run()
                self.assertEqual(result["window_items"],cols*rows)
                self.assertEqual(result["vision_frame"],1)
                self.assertEqual(result["effect_frame"],2)
                self.assertEqual(f.reads,5)
                self.assertEqual(result["moves"],len(f.steps))
                self.assertGreater(len(f.steps),24)
                self.assertLessEqual(f.now,.134)
                self.assertEqual(len({p for t,p in f.steps}),len(f.steps))
                self.assertTrue(all(b[0]>a[0] for a,b in zip(f.steps,f.steps[1:])))

    def test_no_guessing_if_missing_or_duplicated(self):
        for state in ("absent","twins"):
            f=Fixture(2,2,state=state)
            with self.subTest(state=state),f.offline():
                with self.assertRaises(ValueError):
                    f.run()
                self.assertEqual(f.steps,[])
                self.assertEqual(f.receipts,[])

    def test_route_stops_on_takeover_geometry_or_target_change(self):
        for change in ("takeover","dpi","crop","duplicate","generation","foreground"):
            f=Fixture(4,3)
            head=dict(f.head)
            typed=[]
            def sender(before):
                self.assertEqual(before,head)
                def accepted(x,y):
                    typed.append((x,y))
                    f.steps.append((f.now,(x,y)))
                    if len(typed)==3:
                        if change=="takeover":
                            f.dll.sky_watch=lambda _:1
                        elif change in ("dpi","generation","foreground"):
                            f.head=dict(head,**{change:False if change=="foreground" else 321})
                        else:
                            other=artifact(4,3,"twins" if change=="duplicate" else "absent",f.size)
                            # Reuse the same backing memory, as a streaming reader would.
                            f.screens[0][0][:]=other.tobytes("raw","BGRX")
                return accepted
            f.sample_sender=sender
            with self.subTest(change=change),f.offline():
                with self.assertRaises((ValueError,RuntimeError)):
                    f.run()
                self.assertEqual(f.receipts,[])
                if change not in ("crop","duplicate"):
                    self.assertEqual(len(typed),3)
                else:
                    self.assertEqual(typed[-1],f.dest)

    def test_speeds_and_clip_boundary(self):
        for speed in ("balanced","fast","deliberate"):
            f=Fixture(2,2,speed=speed)
            with f.offline():
                f.run()
                if speed=="fast":
                    self.assertEqual(f.steps,[(0.,f.dest)])
                elif speed=="deliberate":
                    self.assertGreater(f.now,.20)
                else:
                    self.assertAlmostEqual(f.now,16/120)
                f.start=(-15,8)
                f.run()
                self.assertEqual(f.steps,[(0.,f.dest)])
                with self.assertRaises(ValueError):
                    pixels.move(f,f.head,(-2,4),lambda:None)

    def test_lost_input_never_retries_with_json(self):
        f=Fixture(2,2)
        def fail(*_):
            raise RuntimeError("stale_generation")
        f.sample_sender=lambda _:fail
        with f.offline(),self.assertRaisesRegex(RuntimeError,"stale_generation"):
            f.run()
        self.assertEqual(f.receipts,[])
        self.assertEqual(f.steps,[])

    def test_bad_timestamps_and_late_review(self):
        area=[0,0,90,90]
        for value in (float("nan"),float("inf"),-1):
            state=dict(window="1.2",bounds=area,foreground=True,generation=1,frames=8,age_ms=value)
            with self.assertRaises(RuntimeError):
                visual.sample(None,lambda:(b"fixture",dict(box=area,frame=8)),lambda:state,lambda:False,area)
        f=Fixture(2,2)
        for age in (float("nan"),float("inf"),-1,451):
            f.age_ms=age
            with self.subTest(age=age),f.offline():
                with self.assertRaises(ValueError):
                    f.run()
                self.assertFalse(f.steps or f.receipts)
        f.age_ms=0.
        elapsed=[10.]
        def late(_):
            elapsed[0]+=.500
            f.now+=.500
        with f.offline(),patch.object(window,"clock",lambda:elapsed[0]),patch.object(visual,"sleep",late):
            with self.assertRaises(ValueError):
                f.run()
        self.assertFalse(f.steps or f.receipts)
