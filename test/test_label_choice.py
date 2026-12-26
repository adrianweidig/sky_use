"""Label policy checks. A local response is simulated. No X11, desktop or HTTP."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.task import Task


class LabelChoice(unittest.TestCase):
    def setUp(self):
        self.model = self.enterContext(patch("skydive_pipeline.text_choice.choose"))
        self.guard = Mock()
        self.endpoint = SimpleNamespace(model="test", url="http://127.0.0.1:8000", protocol="decide")
        self.settings = SimpleNamespace(decision_mode="model", decision=self.endpoint,
                                        min_confidence=.65, min_margin=.15)
        self.task = Task("Private session context", self.settings)
        self.labels = ["First", "Second", "Third"]
        self.request = dict(goal="Number two", labels=self.labels)

    def advise(self):
        return self.task.suggest(self.request, guard=self.guard)

    def test_duplicates_cannot_break_a_tie_or_leak_data(self):
        self.request.update(goal="  TWO   words ", labels=["two words", "tWo   Words", "other"])
        self.assertEqual(self.advise()["reason"], "duplicate_labels")
        self.request["goal"] = "choose a pair"
        self.assertIsNone(self.advise()["index"])
        self.model.assert_not_called()
        self.guard.assert_not_called()

    def test_exact_without_a_model_or_imported_settings(self):
        self.settings.decision = None
        self.request["goal"] = "  sEcOnd "
        result = self.advise()
        self.assertEqual((result["index"], result["model_calls"], self.task.decisions), (1, 0, 0))
        self.assertFalse(result["verified"])
        self.assertTrue(result["advisory"])
        self.model.assert_not_called()

    def test_output_is_bounded_and_only_the_explicit_text_is_submitted(self):
        self.model.return_value = dict(choice_index=1, probabilities=[.05, .90, .02, .03])
        result = self.advise()
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual((result["index"], result["reason"]), (1, "semantic"))
        args = self.model.call_args
        self.assertEqual(args.args[1], self.request["goal"])
        self.assertEqual(args.args[3], [*self.labels, "No unique match"])
        self.assertNotIn("Private session context", str(args))
        self.assertEqual(set(result), {"index", "reason", "advisory", "verified", "source",
                                       "model_calls", "elapsed_ms"})
        self.assertEqual(self.task.describe()["actions"], 0)

    def test_positive_answer_must_follow_the_label_after_rotation(self):
        for other, expected in ((0, 1), (1, None), (2, None), (3, None)):
            with self.subTest(other=other):
                vector = [.05] * 4
                vector[other] = .85
                self.model.side_effect = [dict(choice_index=1, probabilities=[.1, .7, .1, .1]),
                                          dict(choice_index=other, probabilities=vector)]
                result = self.advise()
                self.assertEqual(result["index"], expected)
                self.assertEqual(result["model_calls"], 2)
                self.assertEqual(self.model.call_args.args[3], ["Second", "Third", "First", "No unique match"])
                self.assertEqual(result["reason"], "disagreement" if expected is None else "confirmed")

    def test_low_score_or_no_unique_match_stops_after_one(self):
        for raw, vector, reason in ((1, [.1, .59, .1, .21], "uncertain"),
                                    (3, [.02, .08, .1, .8], "no_unique_match")):
            self.model.return_value = dict(choice_index=raw, probabilities=vector)
            result = self.advise()
            self.assertEqual((result["index"], result["reason"], result["model_calls"]), (None, reason, 1))

    def test_invalid_unsupported_or_nonlocal_requests_are_rejected(self):
        for labels in (["only"], ["x"] * 9, ["a", "  "], ["a", "no UNIQUE match"], ["a", "\nx"],
                       [False, "x"], ["a", "b" * 181]):
            self.request["labels"] = labels
            with self.assertRaises(ValueError):
                self.advise()
        self.request["labels"] = self.labels
        for url in ("http://localhost:8000", "http://192.0.2.1:8000"):
            self.endpoint.url = url
            with self.assertRaises(ValueError):
                self.advise()
        self.endpoint.url = "http://127.0.0.1:8000"
        self.endpoint.remote = True
        with self.assertRaises(ValueError):
            self.advise()
        self.endpoint.remote = False
        self.settings.decision_mode = "events"
        with self.assertRaises(ValueError):
            self.advise()
        self.model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
