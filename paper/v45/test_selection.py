"""Offline checks for the archived holdout and its separate Spanish regression."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regression
import selection as study


def answer(choice, scores):
    return {"choice": choice, "scores": scores}


class Selection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = study.workload()
        cls.archive = json.loads(study.RAW.read_text("utf-8"), object_pairs_hook=study.unique)

    def test_twenty_four_tasks_three_rotations_and_balanced_method_order(self):
        items = sorted((sha256(f"v45/{lang}/{task}/{turn}".encode()).digest(), lang, task, turn)
                       for lang in ("en", "de") for task in range(1, 13) for turn in range(3))
        methods = tuple(permutations(("exact", "model", "hybrid", "suggest")))
        original = {}
        for i, (item, entry) in enumerate(zip(items, self.work, strict=True)):
            number, task, turn, case, order = entry
            self.assertEqual((number, case.language, task, turn, order), (i + 1, *item[1:], methods[i % 24]))
            labels = case.labels[-turn:] + case.labels[:-turn]
            row = (case.goal, case.kind, labels, case.expected)
            self.assertEqual(original.setdefault((case.language, task), row), row)
        self.assertEqual(len(original), 24)
        self.assertEqual(Counter(row[1] for row in original.values()),
                         {"exact": 6, "semantic": 8, "absent": 6, "ambiguous": 4})

    def test_holdout_totals_exclude_the_separate_regression(self):
        result = study.summarize(self.archive, self.work)
        self.assertEqual(result["report_sha256"], study.REPORT)
        self.assertEqual((result["trials"], result["rechecks"], result["errors"]), (288, [], []))
        expected = {
            # Actions, abstentions, missed targets, requests, median and nearest-rank p95.
            "exact": (18, 30, 24, 0, 0.0063, 0.0276),
            "model": (42, 30, 0, 72, 118.84095, 174.9803),
            "hybrid": (42, 30, 0, 54, 116.7101, 168.4614),
            "suggest": (42, 30, 0, 54, 112.5374, 161.8227),
        }
        self.assertEqual(set(result["routes"]), set(expected))
        for name, values in expected.items():
            row = result["routes"][name]
            self.assertEqual(tuple(row[k] for k in ("correct_action", "safe_abstention", "missed_target",
                                                    "calls", "median_ms", "p95_ms")), values)
            self.assertEqual((row["correct"], row["wrong_action"]), (sum(values[:2]), 0))

    def test_missing_repeated_or_misordered_rows_and_changed_metadata(self):
        for mutate in (
            lambda d: d["trials"].pop(),
            lambda d: d["trials"].append(d["trials"][0]),
            lambda d: d["trials"].__setitem__(1, d["trials"][0]),
            lambda d: d["trials"].__setitem__(slice(0, 2), d["trials"][1::-1]),
            lambda d: d["trials"][0].update(case=True),
            lambda d: d["trials"][4].update(case=1),
            lambda d: d["trials"][0].update(requests=d["trials"][1]["requests"]),
            lambda d: d["trials"][1].update(requests=[]),
            lambda d: d["trials"][1].update(index=True),
            lambda d: d["trials"][1].update(reason="wrong_action"),
            lambda d: d["trials"][1].update(elapsed_ms=0),
            lambda d: d["trials"][1].update(elapsed_ms=0.0000001),
            lambda d: d["trials"][1].update(elapsed_ms=float("inf")),
            lambda d: d["sources"].update({"paper/v45/holdout.json": "0" * 64}),
            lambda d: d.update(fixture="0" * 64),
            lambda d: d.update(version="4.4.0"),
            lambda d: d.update(model="other"),
            lambda d: d.update(min_confidence=True),
            lambda d: d.update(min_margin=-1),
        ):
            data = deepcopy(self.archive)
            mutate(data)
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                study.summarize(data, self.work)

    def test_recheck_adds_one_request_but_never_a_new_trial(self):
        data = deepcopy(self.archive)
        number, task, turn, case, _ = self.work[0]
        row = data["trials"][3]
        self.assertEqual((row["method"], row["index"]), ("suggest", 1))
        row.update(reason="confirmed", requests=[answer(1, [.1, .7, .1, .1]), answer(0, [.95, .02, .02, .01])])
        report = study.summarize(data, self.work)
        counts = report["routes"]["suggest"]
        self.assertEqual((report["trials"], counts["calls"], counts["correct"]), (288, 55, 72))
        self.assertEqual(report["rechecks"], [[number, case.language, task, turn, "confirmed"]])
        self.assertNotEqual(report["report_sha256"], study.REPORT)
        row.update(reason="semantic", index=0, requests=[answer(0, [.9, .05, .04, .01])])
        report = study.summarize(data, self.work)
        self.assertEqual(report["errors"], [[number, case.language, task, turn, "suggest"]])
        counts = report["routes"]["suggest"]
        self.assertEqual((counts["calls"], counts["correct"], counts["wrong_action"]), (54, 71, 1))

    def test_invalid_probability_vectors_and_choices(self):
        for trace in (answer(False, [1, 0, 0, 0]), answer(4, [1, 0, 0, 0]),
                      answer(1, [1, 0, 0, 0]), answer(0, [1, 0, 0]), answer(0, [.6, .2, .1, 0]),
                      answer(0, [1, 0, 0, False]), answer(0, [1, 0, 0, float("nan")])):
            with self.subTest(trace=trace), self.assertRaises(ValueError):
                study.decode(trace, self.work[0][3], .65, .15)
        with self.assertRaises(ValueError):
            json.loads('{"choice": 1, "choice": 2}', object_pairs_hook=study.unique)


class SpanishRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = regression.original()
        cls.archive = json.loads(regression.ARCHIVE.read_text("utf-8"), object_pairs_hook=study.unique)

    def test_archived_missing_speed_target_is_not_an_action(self):
        self.assertEqual(study.fingerprint(self.archive), regression.SHA)
        self.assertEqual((self.archive["case"], self.case.language, self.case.expected), (103, "es", None))
        trial = self.archive["trial"]
        self.assertEqual([r["choice"] for r in trial["requests"]], [0, 3])
        self.assertEqual((trial["reason"], trial["index"]), ("disagreement", None))
        self.assertEqual(regression.validate(self.archive, self.case), "safe_abstention")

    def test_rotated_position_two_confirms_original_zero_but_repeating_zero_does_not(self):
        data = deepcopy(self.archive)
        trial = data["trial"]
        trial["requests"][1] = answer(2, [.01, .02, .96, .01])
        trial.update(index=0, reason="confirmed")
        self.assertEqual(regression.validate(data, self.case), "wrong_action")
        trial["requests"][1] = answer(0, [.96, .02, .01, .01])
        with self.assertRaises(ValueError):
            regression.validate(data, self.case)
        trial.update(index=None, reason="disagreement")
        self.assertEqual(regression.validate(data, self.case), "safe_abstention")

    def test_confidence_margin_and_recheck_cutoffs(self):
        def replay(scores, reason, index=None, minimum=.65, margin=.15):
            trial = dict(requests=[answer(0, scores)], index=index, reason=reason)
            return study.evaluate(self.case, "suggest", trial, minimum, margin)

        self.assertEqual(replay([.9, .1, 0, 0], "semantic", 0), "wrong_action")
        self.assertEqual(replay([.649, .351, 0, 0], "uncertain"), "safe_abstention")
        self.assertEqual(replay([.625, .375, 0, 0], "uncertain", minimum=.625, margin=.2501), "safe_abstention")
        self.assertEqual(replay([.5, .5, 0, 0], "uncertain", minimum=.5, margin=0), "safe_abstention")
        for scores, minimum, margin in (([.899, .101, 0, 0], .65, .15), ([.65, .35, 0, 0], .65, .15),
                                        ([.625, .375, 0, 0], .625, .25)):
            with self.subTest(scores=scores), self.assertRaisesRegex(ValueError, "Missing rotated answer"):
                replay(scores, "semantic", 0, minimum, margin)

    def test_regression_rejects_bad_metadata_duration_and_call_counts(self):
        for mutate in (
            lambda d: d.update(case=102),
            lambda d: d.update(source="0" * 64),
            lambda d: d.update(model=""),
            lambda d: d.update(version=""),
            lambda d: d.update(min_confidence=True),
            lambda d: d.update(min_margin=1.1),
            lambda d: d["trial"].update(elapsed_ms=-1),
            lambda d: d["trial"].update(elapsed_ms=float("nan")),
            lambda d: d["trial"]["requests"].pop(),
            lambda d: d["trial"]["requests"].append(d["trial"]["requests"][0]),
        ):
            data = deepcopy(self.archive)
            mutate(data)
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                regression.validate(data, self.case)


if __name__ == "__main__":
    unittest.main()
