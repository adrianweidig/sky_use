"""Privacy and evidence checks for a trusted, optional, local classification path."""
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.control import authorized_keys,Decisions
from skydive_pipeline.motion_advisor import MotionAdvisor
from skydive_pipeline.task import Task


class Tests(unittest.TestCase):
    def setUp(self):
        self.payload=[]
        self.task=Task("Align the pointer", SimpleNamespace(), "Done")
        self.allowed={"A0":("left","right")}
        self.options={"A0":"Turn towards visible shape"}
        def decide(context,question,labels):
            self.payload.append((context,question,labels))
            return dict(model="local",choice_index=0,choice=labels[0],probabilities=[.98,.01,.01])
        self.adapter=MotionAdvisor("local",decide)
        self.visible=dict(marker_visible=True,motion_target=True,axis="angle",relative_to_marker="CLOCKWISE")

    def test_select_whitelisted_key_set_and_drop_extraneous_state(self):
        answer=self.adapter.choose(self.task,self.options,dict(self.visible,ocr="SECRET",window="PRIVATE"))
        self.assertEqual(authorized_keys(answer,self.allowed,{"left","right"},50),("left","right"))
        context,question,labels=self.payload[0]
        self.assertIn("CLOCKWISE",context)
        self.assertNotIn("SECRET",repr(self.payload))
        self.assertNotIn("PRIVATE",repr(self.payload))
        self.assertEqual(authorized_keys(answer,self.allowed,{"left"},50),())
        self.assertEqual(authorized_keys(answer,self.allowed,{"left","right"},1201),())

    def test_confident_action_cannot_override_occlusion(self):
        for field in ("marker_visible","motion_target"):
            answer=self.adapter.choose(self.task,self.options,dict(self.visible,**{field:False}))
            self.assertEqual(authorized_keys(answer,self.allowed,{"left","right"},50),())

    def test_reject_wrong_model_and_invalid_vote(self):
        vote=self.adapter.decide("","",["A","B","C"])
        for change in ({"model":"other"},{"choice_index":True},{"choice":"not available"},
                       {"probabilities":[.2,.3,.5]},{"probabilities":[1.,0.,float("nan")]}):
            callback=lambda *args:dict(vote,choice=self.options["A0"],**change) if "choice" not in change else dict(vote,**change)
            with self.assertRaises(ValueError):
                MotionAdvisor("local",callback).choose(self.task,self.options,self.visible)

    def test_pool_sends_no_image_to_text_classifier(self):
        pool=Decisions(self.task,self.options,lambda:True,False,parallel=1)
        pool.advisor=self.adapter
        pool.needs_pixels=False
        class Source:
            size,frame=(16,16),17
            @property
            def pixels(self):
                raise AssertionError("Unexpected image copy")
        try:
            with patch("skydive_pipeline.inference.Image.frombuffer",side_effect=AssertionError):
                pool.offer(Source(),time.perf_counter(),self.visible)
                until=time.perf_counter()+2.
                while not pool.result and not pool.error and time.perf_counter()<until:
                    time.sleep(.005)
                self.assertIsNone(pool.error)
                self.assertEqual(pool.result[2]["choice"],"A0")
        finally:pool.close()

if __name__=="__main__":
    unittest.main()
