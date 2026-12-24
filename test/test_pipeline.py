import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pydantic import ValidationError
from skydive_pipeline.config import Endpoint, Settings
from skydive_pipeline.decision import Decision
from skydive_pipeline.grounding import Grounding, parse_box
from skydive_pipeline.safety import Safety, SafetyBlock
from skydive_pipeline.types import Action, Element
from skydive_pipeline.decision import question, STATES
from skydive_pipeline.transport import systemone_payload


class PipelineTests(unittest.TestCase):
    def test_only_local_approved_endpoints(self):
        for url, model in [
            ("https://example.com", "Cloudflare/clef-flash"),
            ("http://127.0.0.1:8101", "unlicensed/model"),
            ("http://user@localhost:8101", "Cloudflare/clef-flash"),
            ("http://localhost:8101/path", "Cloudflare/clef-flash"),
        ]:
            with self.assertRaises(ValidationError):
                Endpoint(url=url, model=model)
        self.assertIsNone(Settings().decision)

    def test_grounding_bounds_and_absence(self):
        self.assertIsNone(parse_box({"not_found": True}, (10, 20, 100, 80)))
        self.assertEqual(parse_box({"box": [100, 200, 500, 700]}, (10, 20, 100, 80)),
                         (20, 36, 40, 40))
        for box in ([100, 200, 50, 300], [0, 0, 1001, 100], [True, 1, 2, 3]):
            with self.assertRaises(ValueError):
                parse_box({"box": box}, (0, 0, 100, 100))

    def test_ambiguous_label_does_not_click(self):
        class Observer:
            def elements(self, source, region):
                return [Element("Next", (0, 0, 10, 10)), Element("Next", (20, 0, 10, 10))]
        with self.assertRaises(ValueError):
            Grounding(Observer(), Settings()).resolve("Next")

    def test_critical_actions_require_single_explicit_approval(self):
        action = Action(action="click", target="Delete", effect="read")
        with self.assertRaises(SafetyBlock):
            Safety().check(action)
        safety = Safety(lambda *_: True)
        safety.authorize(action)
        safety.check(action)
        with self.assertRaises(SafetyBlock):
            safety.check(action)
        with self.assertRaises(SafetyBlock):
            safety.context("powershell.exe")

    def test_unsafe_input_is_rejected(self):
        for action in (Action(action="key", key="alt+f4"),
                       Action(action="type", target="Search", text="abc\ncommand")):
            with self.assertRaises(SafetyBlock):
                Safety().check(action)
        with self.assertRaises(SafetyBlock):
            Safety().check(Action(action="key", key="enter"))

    def test_focus_requires_explicit_window(self):
        with self.assertRaises(ValidationError):
            Action(action="focus")
        self.assertEqual(Action(action="focus", window="123.456").window, "123.456")
        with self.assertRaises(ValidationError):
            Action(action="click", window="123.456")

    @patch("skydive_pipeline.transport.systemone_format", return_value="criteria")
    def test_current_systemone_schema(self, _):
        payload = {"state":"test", "questions":{"state":question(STATES)}}
        result = systemone_payload(Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")).decision, payload)
        q = result["questions"]["state"]
        self.assertEqual(set(q), {"type", "instructions", "criteria"})
        self.assertEqual(set(q["criteria"]), set(STATES))

    def test_choice_answer_with_named_probability_map(self):
        response = {"answers":{"state":{"choice":"ACT","probabilities":{"ACT":.9,"REPLAN":.1}}}}
        with patch("skydive_pipeline.decision.post", return_value=response):
            self.assertEqual(Decision(Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice"))).classify("goal", Action(action="wait"), b"x")[0], "ACT")

    def test_resolved_label_cannot_override_safety(self):
        with self.assertRaises(SafetyBlock):
            Safety().check(Action(action="click", target="Symbol"), "Delete")

    @patch("skydive_pipeline.decision.post")
    def test_decision_thresholds(self, post):
        post.return_value = {"answers": [{"name": "state", "choice": "ACT",
            "probabilities": [{"value": "ACT", "probability": .9},
                              {"value": "REPLAN", "probability": .1}]}]}
        d = Decision(Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")))
        self.assertEqual(d.classify("goal", Action(action="wait"), b"image")[0], "ACT")
        post.return_value["answers"][0]["probabilities"][0]["probability"] = .55
        post.return_value["answers"][0]["probabilities"][1]["probability"] = .45
        self.assertEqual(d.classify("goal", Action(action="wait"), b"image")[0], "REPLAN")


if __name__ == "__main__":
    unittest.main()
