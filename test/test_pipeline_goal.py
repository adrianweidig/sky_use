"""Contract and feedback tests for SkyUse desktop sessions."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import skytools
from skydive_pipeline.task import Task
from skydive_pipeline.config import Settings
from skydive_pipeline.decision import Decision


class GoalTests(unittest.TestCase):
    def setUp(self):
        self.task=Task("Ansicht öffnen",Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")),"Darstellung")

    def test_goal_required_and_clean(self):
        self.assertIn("goal",skytools.specs["start"][1]["required"])
        for goal in (None, "", "   ", "a\nb", "x"*601):
            with self.assertRaises(ValueError):
                Task(goal,Settings())
        self.assertNotIn(self.task.goal,json.dumps(self.task.describe()))

    @patch("skydive_pipeline.decision.post")
    def test_session_keeps_goal_for_assessment_and_selection(self,post):
        self.task.progress([{"action":"type","text":"private","applied":True},
                            {"action":"focus","applied":True},{"action":"preview","applied":False}])
        post.return_value={"answers":{"state":{"choice":"ACT","probabilities":{"ACT":.96,"WAIT":.04}}}}
        self.assertEqual(self.task.assess(b"img","Spielen")["state"],"ACT")
        state=post.call_args.args[2]["state"]
        self.assertEqual(state["context"]["recent_actions"],["type","focus"])
        self.assertEqual(state["context"]["success_label"],"Darstellung")
        self.assertEqual(state["goal"],self.task.goal)
        self.assertNotIn("private",json.dumps(state))
        post.return_value={"answers":{"target":{"choice":"T0","probabilities":{"T0":.95,"NONE":.05}}}}
        self.assertEqual(self.task.choose(b"img","Starten",["Start"])[0],0)
        self.assertEqual(post.call_args.args[2]["state"]["goal"],self.task.goal)
        self.assertEqual(self.task.describe()["model_calls"],2)

    @patch("skydive_pipeline.decision.post")
    def test_model_cannot_force_ambiguous_choice(self,post):
        for chosen,scores in [("NONE",{"NONE":.92,"T0":.08}),("T0",{"NONE":.45,"T0":.55}),
                              ("T0",{"NONE":.9,"T0":.1}),("T0",{"T0":1}),
                              ("T0",{"NONE":.1,"T0":float("nan")})]:
            post.return_value={"answers":{"target":{"choice":chosen,"probabilities":scores}}}
            with self.assertRaises(ValueError):
                self.task.choose(b"img","Go",["Next"])

    def test_same_session_cannot_replace_goal(self):
        with self.assertRaises(ValueError):
            skytools.invoke("skydive_pipeline",{"session":"0"*24,"goal":"Replace task"})


if __name__=="__main__":
    unittest.main()
