"""One or many in-flight assessments. Never retain answers across source changes."""
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.watcher import DecisionStream
from skydive_pipeline.frames import RegionStream
from skydive_pipeline.task import Task
from skydive_pipeline.config import Settings


class Buffer:
    def __init__(self,dll,generation,region,size):
        self.size=size
        self.generation=generation
        self.frame=0
        self.age_ms=1.
        self.pixels=bytearray(size[0]*size[1]*4)

    def next(self):
        if self.frame:
            time.sleep(.005)
            return
        self.frame=1
        return self.pixels


class Burst(Buffer):
    def next(self):
        if self.frame>=8:
            time.sleep(.003)
            return
        self.frame+=1
        self.pixels[:]=bytes([self.frame*20]*4)*(len(self.pixels)//4)
        return self.pixels


def wait_event(test):
    deadline=time.monotonic()+2
    while not test() and time.monotonic()<deadline:time.sleep(.005)
    return bool(test())


class StreamTest(unittest.TestCase):
    def test_no_service_no_live_requests(self):
        empty=Task("Test",Settings())
        with patch("subprocess.Popen",side_effect=AssertionError("Process start")), \
                patch("socket.create_connection",side_effect=AssertionError("Socket")), \
                self.assertRaisesRegex(ValueError,"Entscheidungsdienst"):
            DecisionStream(self.dll,empty,self.target,"Open",None,lambda:15)

    def setUp(self):
        self.task=Task("Open view",Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")),"Ready")
        self.target={"window":"15.3","bounds":[10,25,48,32],"generation":1}
        self.second=dict(self.target,window="19.3",generation=2)
        self.dll=Mock()
        self.dll.sky_watch.return_value=0

    @patch("skydive_pipeline.watcher.RegionStream",Buffer)
    def test_scoped_stream_discards_inflight_result_on_switch(self):
        called,released,finished=threading.Event(),threading.Event(),threading.Event()
        def infer(image,question):
            called.set()
            released.wait(2)
            finished.set()
            return {"state":"ACT"}
        self.task.assess=infer
        s=DecisionStream(self.dll,self.task,self.target,"Open",[0,0,20,20],lambda:15)
        try:
            self.assertTrue(called.wait(2))
            s.switch(self.second)
            released.set()
            self.assertTrue(finished.wait(2))
            r=s.report()
            self.assertEqual((r["state"],r["processed"]),("outside_region",0))
            self.assertNotIn("latest",r)
        finally:
            released.set()
            s.stop()

    @patch("skydive_pipeline.watcher.RegionStream",Buffer)
    def test_background_and_explicit_focus(self):
        foreground=[16]
        self.task.assess=Mock(return_value={"state":"ACT"})
        s=DecisionStream(self.dll,self.task,self.target,"Open",None,lambda:foreground[0])
        try:
            self.assertEqual(s.report()["state"],"background")
            self.task.assess.assert_not_called()
            foreground[0]=15
            self.assertTrue(wait_event(lambda:s.report()["processed"]==1))
            self.assertEqual(s.report()["latest"]["generation"],1)
            foreground[0]=19
            self.assertNotIn("latest",s.report())
            s.switch(self.second)
            self.assertTrue(wait_event(lambda:s.report()["processed"]==2))
            self.assertEqual(s.report()["latest"]["generation"],2)
            self.assertEqual(self.task.assess.call_count,2)
        finally:s.stop()

    def test_no_out_of_bounds_or_upscale(self):
        for rect,size in [((-1,0,48,32),None),((0,0,48,32),(49,20)),((0,0,48,32),(0,0))]:
            with self.assertRaises(ValueError):RegionStream(self.dll,1,rect,size)
        with self.assertRaises(ValueError):
            DecisionStream(self.dll,self.task,self.target,"Check",[40,24,30,30],lambda:15)

    @patch("skydive_pipeline.watcher.RegionStream",Burst)
    def test_only_latest_of_eight_is_visible_then_switch_revokes_all(self):
        from PIL import Image
        import io
        gates=[threading.Event() for i in range(8)]
        started=[threading.Event() for i in range(8)]
        def infer(image,question):
            with Image.open(io.BytesIO(image)) as im:
                i=round(im.getpixel((1,1))[0]/20)-1
            started[i].set()
            if not gates[i].wait(4):raise RuntimeError("Gate expired")
            return {"state":"ACT","id":i+1}
        self.task.assess=infer
        stream=DecisionStream(self.dll,self.task,self.target,"Open",[0,0,20,20],lambda:15,parallel=8)
        try:
            self.assertTrue(wait_event(lambda:all(s.is_set() for s in started)))
            gates[7].set()
            self.assertTrue(wait_event(lambda:stream.report().get("latest",{}).get("id")==8))
            for g in gates[:5]:g.set()
            self.assertTrue(wait_event(lambda:stream.report()["requests"]["older_discarded"]==5))
            r=stream.report()
            self.assertEqual(r["requests"]["max_active"],8)
            self.assertEqual((r["processed"],r["latest"]["frame"]),(1,8))
            stream.switch(self.second)
            for g in gates:g.set()
            self.assertTrue(wait_event(lambda:stream.pool is None))
            self.assertEqual(stream.report()["state"],"outside_region")
            self.assertNotIn("latest",stream.report())
        finally:
            for g in gates:g.set()
            stream.stop()

    @patch("skydive_pipeline.watcher.RegionStream",Buffer)
    def test_control_hides_pending_watch_and_restarts_from_new_pixels(self):
        self.task.assess=Mock(return_value={"state":"ACT"})
        stream=DecisionStream(self.dll,self.task,self.target,"Open",None,lambda:15,parallel=2)
        try:
            self.assertTrue(wait_event(lambda:stream.report()["processed"]==1))
            self.task.control_running.set()
            self.assertNotIn("latest",stream.report())
            self.assertTrue(wait_event(lambda:stream.pool is None))
            self.assertEqual(stream.report()["state"],"paused")
            stream.switch(dict(self.target,generation=3))
            self.task.control_running.clear()
            self.assertTrue(wait_event(lambda:stream.report()["processed"]==2))
            self.assertEqual(stream.report()["latest"]["generation"],3)
        finally:stream.stop()

    @patch("skydive_pipeline.watcher.RegionStream",Buffer)
    def test_multiple_suggestions_on_each_view_use_a_single_image(self):
        items=[f"Choose tab {i}" for i in range(8)]
        req=Mock(return_value={"items":[{"index":i,"state":"WAIT"} for i in range(8)],
                               "model_requests":1,"elapsed_ms":212})
        self.task.assess_many=req
        stream=DecisionStream(self.dll,self.task,self.target,items,None,lambda:15,parallel=8,
                              latency_target_ms=780,stagger_ms=50)
        try:
            for gen in (1,2):
                if gen>1:stream.switch(dict(self.target,generation=gen))
                self.assertTrue(wait_event(lambda:stream.report()["processed"]==gen))
                latest=stream.report()["latest"]
                self.assertEqual(len(latest["items"]),8)
                self.assertEqual(req.call_count,gen)
                frame,choices=req.call_args.args
                self.assertIsInstance(frame,bytes)
                self.assertEqual(choices,items)
                self.assertNotIn(items[0],str(latest))
        finally:stream.stop()

    def test_reject_invalid_or_remote_batch_before_reading_any_frames(self):
        from types import SimpleNamespace
        for proposals in ([],["Step"]*2,["x"*181],[str(n) for n in range(17)]):
            with self.assertRaises(ValueError):
                DecisionStream(self.dll,self.task,self.target,proposals,None,lambda:15)
        self.task.settings=SimpleNamespace(decision_mode="model",decision=SimpleNamespace(remote=True))
        with self.assertRaises(ValueError):
            DecisionStream(self.dll,self.task,self.target,["Show"],[0,0,20,20],lambda:15)
        self.assertFalse(self.dll.mock_calls)

if __name__=="__main__":unittest.main()
