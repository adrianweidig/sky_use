import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.config import Settings
from skydive_pipeline.pipeline import Pipeline
from skydive_pipeline.types import Element, Plan, Snapshot
from skydive_pipeline.decision import Decision
from skydive_pipeline.grounding import parse_box


class NativeFixture:
    def __init__(self):
        self.clicked = False
        self.closed = False

    def context(self, window):
        return {"app":"example.exe"}

    def open(self, window, activate):
        return {}

    def arm(self):
        pass

    def check(self):
        pass

    def activity(self, name):
        pass

    def call(self, cmd, **kwargs):
        if cmd == "send":
            self.clicked = True
        return {}

    def close(self):
        self.closed = True


class ObserverFixture:
    def __init__(self, native):
        self.native = native

    def start(self):
        return self

    def snapshot(self, **kwargs):
        return Snapshot(1, 1, 0)

    def elements(self, source, region=None):
        label = "Completed" if self.native.clicked else "Start"
        return [Element(label, (10, 10, 20, 20), source)]

    def image(self):
        return b"image", (0, 0, 100, 100)

    def close(self):
        pass


class FlowTests(unittest.TestCase):
    @patch("skydive_pipeline.pipeline.Observer", ObserverFixture)
    @patch("skydive_pipeline.pipeline.Decision")
    def test_existing_goal_is_preserved_through_verification(self, decision):
        from skydive_pipeline.task import Task
        task=Task("Open test window",Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")),"Completed")
        task.progress([{"action":"focus","applied":True}])
        classify=decision.return_value.classify
        classify.side_effect=[("ACT",{}),("DONE",{})]
        result=Pipeline(task.settings,NativeFixture(),task=task).run("123.456",task.goal,
            [{"action":"click","target":"Start","expect":"Completed"}],True)
        self.assertEqual(result["status"],"DONE")
        self.assertEqual(classify.call_args_list[0].kwargs["context"]["recent_actions"],["focus"])
        self.assertEqual(classify.call_args.kwargs["context"],
                         {"recent_actions":["focus","click"],"success_label":"Completed"})
        self.assertEqual(task.describe()["model_calls"],2)
        self.assertEqual(task.describe()["actions"],2)

    @patch("skydive_pipeline.pipeline.Observer", ObserverFixture)
    @patch("skydive_pipeline.pipeline.Planner")
    @patch("skydive_pipeline.pipeline.Decision")
    def test_recovery_after_verified_step_is_bounded(self, decision, planner):
        planner.return_value.plan.side_effect = [
            Plan.model_validate({"steps":[{"action":"click","target":"Start","expect":"Completed"},
                                          {"action":"click","target":"Old"}]}),
            Plan.model_validate({"steps":[{"action":"click","target":"Completed","expect":"Completed"}]})]
        decision.return_value.classify.side_effect = [("ACT", {}), ("REPLAN", {}), ("ACT", {}), ("DONE", {})]
        native = NativeFixture()
        result = Pipeline(Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice"),planner=dict(url="http://127.0.0.1:2",model="Qwen/Qwen2.5-VL-32B-Instruct")), native).run("123.456", "Open", apply=True)
        self.assertEqual(result["status"], "DONE")
        self.assertEqual(len(result["steps"]), 2)
        self.assertEqual(planner.return_value.plan.call_count, 2)
        self.assertIn("Completed", planner.return_value.plan.call_args.kwargs["reason"])

    @patch("skydive_pipeline.decision.post")
    def test_visual_target_requires_confident_yes(self, post):
        decision = Decision(Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")))
        for choice, yes, no, expected in (("YES", .94, .06, True),
                                          ("YES", .70, .30, False),
                                          ("NO", .10, .90, False)):
            with self.subTest(choice=choice, yes=yes):
                post.return_value = {"answers":{"target":{"choice":choice,
                    "confidence":max(yes, no), "probabilities":{"YES":yes,"NO":no}}}}
                self.assertEqual(decision.verify_target("Open", "Start", [10, 10, 30, 30], b"image"), expected)

    def test_empty_or_absent_visual_box_is_never_clicked(self):
        self.assertIsNone(parse_box({"not_found":True}, (0, 0, 100, 100)))
        with self.assertRaises(ValueError):
            parse_box({"box":[100, 100, 100, 200]}, (0, 0, 100, 100))

    @patch("skydive_pipeline.pipeline.Observer", ObserverFixture)
    def test_verified_action_and_cleanup(self):
        native = NativeFixture()
        settings = Settings(decision_mode="events")
        result = Pipeline(settings, native).run("123.456", "Start test",
            [{"action":"click","target":"Start","effect":"navigate","expect":"Completed"}], True)
        self.assertEqual(result["status"], "STEPS_COMPLETE")
        self.assertTrue(result["steps"][0]["verified"])
        self.assertTrue(native.clicked)
        self.assertTrue(native.closed)

    @patch("skydive_pipeline.pipeline.Observer", ObserverFixture)
    def test_denied_action_never_sends_input(self):
        native = NativeFixture()
        result = Pipeline(Settings(decision_mode="events"), native).run("123.456", "Delete",
            [{"action":"click","target":"Delete","effect":"delete"}], True)
        self.assertEqual(result["status"], "SAFETY_BLOCK")
        self.assertFalse(native.clicked)
        self.assertTrue(native.closed)
