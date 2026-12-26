"""Verify archived text choices and synthetic edits without opening a decision connection."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
import check_semantic as check


class SemanticTests(unittest.TestCase):
    def setUp(self):
        for name in ("_binding", "_trial", "benchmark"):
            self.enterContext(patch.object(check.bench, name, side_effect=AssertionError("live path")))
        self.run_data = json.loads(check.ARCHIVE.read_text(encoding="utf-8"))

    def invalid(self, path, *values):
        for value in values:
            with self.subTest(path=path, value=value):
                run = deepcopy(self.run_data)
                item = run
                for key in path[:-1]:
                    item = item[key]
                item[path[-1]] = value
                with self.assertRaises(ValueError):
                    check.summarize(run)

    def test_published_results_and_first_call_included(self):
        out = StringIO()
        with redirect_stdout(out):
            check.main([])
        result = json.loads(out.getvalue())
        self.assertEqual(result["dataset"], "archive")
        self.assertEqual(result["case_counts"], dict(exact=4, semantic=4, absent=2, ambiguous=2))
        self.assertEqual(result["languages"], dict(en=6, de=6))
        self.assertEqual((result["trials"], result["model_calls"], result["repeated_calls"]), (36, 20, 8))
        self.assertEqual(result["first_inference"], dict(case=1, method="model", elapsed_ms=191.8971))
        for method, correct, calls, median in (("exact", 8, 0, .00415), ("model", 12, 12, 85.6958),
                                               ("hybrid", 12, 8, 81.30065)):
            row = result["summary"][method]
            self.assertEqual((row["trials"], row["correct"], row["model_calls"]), (12, correct, calls))
            self.assertEqual((row["median_ms"], row["safe_abstentions"]), (median, 4))
            elapsed = sum(t["elapsed_ms"] for t in self.run_data["trials"] if t["method"] == method)
            self.assertAlmostEqual(row["total_ms"], elapsed, places=6)
        self.assertEqual(result["outcomes_by_class"]["semantic"]["exact"], {"missed_target": 4})

    def test_published_retest_uses_fixed_cases_and_rechecks_totals(self):
        out = StringIO()
        with redirect_stdout(out):
            check.main(["--release", "4.6.1"])
        result = json.loads(out.getvalue())
        self.assertEqual(result["dataset"], "archive")
        self.assertEqual(result["skyuse_version"], "4.6.1")
        self.assertEqual(result["fixture_sha256"], self.run_data["fixture_sha256"])
        self.assertEqual((result["trials"], result["model_calls"], result["repeated_calls"]), (36, 20, 8))
        self.assertEqual(result["first_inference"]["elapsed_ms"], 149.4748)
        for method, hits, calls, latency in (("exact", 8, 0, .00525),
                                              ("model", 12, 12, 89.7267),
                                              ("hybrid", 12, 8, 70.1137)):
            totals = result["summary"][method]
            self.assertEqual((totals["correct"], totals["model_calls"], totals["median_ms"]),
                             (hits, calls, latency))
            self.assertEqual(totals["safe_abstentions"], 4)
        with patch.object(check, "archives", return_value={"4.6.1": (check.ARCHIVE, check.ARCHIVE_SHA256)}):
            with self.assertRaisesRegex(ValueError, "Wrong release"):
                check.results(release="4.6.1")
        with self.assertRaises(ValueError):
            check.results(local=check.ARCHIVE, release="4.6.1")

    def test_own_run_with_misses_wrong_actions_and_tied_scores(self):
        data = self.run_data
        data.update(model="custom-local", checkpoint=None, protocol="systemone")
        for row in data["trials"]:
            if (row["case"], row["method"]) == (2, "model"):
                row.update(raw_choice="C", probabilities=dict(A=.3, B=.1, C=.6, NONE=0),
                           threshold_passed=False, selected=None, outcome="missed_target")
            elif (row["case"], row["method"]) == (3, "hybrid"):
                row.update(raw_choice="A", probabilities=dict(A=1, B=0, C=0, NONE=0),
                           threshold_passed=True, selected="Deutsch", outcome="wrong_action")
            elif (row["case"], row["method"]) == (4, "model"):
                row.update(raw_choice="A", probabilities=dict(A=.5, B=0, C=.5, NONE=0),
                           threshold_passed=False, selected=None, outcome="safe_abstention")
        for method in check.bench.METHODS:
            data["summary"][method] = check.bench._summary([r for r in data["trials"] if r["method"] == method])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "local.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(check, "ARCHIVE", path), self.assertRaisesRegex(ValueError, "checksum"):
                check.results()
            out = StringIO()
            with redirect_stdout(out):
                check.main(["--local", str(path)])
            result = json.loads(out.getvalue())
        self.assertEqual(result["dataset"], "local_unverified")
        self.assertEqual(result["summary"]["model"]["missed_targets"], 1)
        self.assertEqual(result["summary"]["hybrid"]["wrong_actions"], 1)
        self.assertEqual(result["outcomes_by_class"]["absent"]["hybrid"],
                         {"safe_abstention": 1, "wrong_action": 1})

    def test_forged_fixture_cannot_redefine_expected_answers(self):
        self.invalid(["cases", 0, "kind"], "semantic")
        self.invalid(["cases", 1, "labels", 0], "Other")
        self.invalid(["orders", 1], self.run_data["orders"][0])
        self.invalid(["keys", 3], "D")
        self.invalid(["question"], "Choose another target")
        self.invalid(["fixture_sha256"], "0" * 64)
        self.run_data["cases"][0]["expected"] = None
        fixture = {k: self.run_data[k] for k in check.FIXTURE}
        self.run_data["fixture_sha256"] = check.fingerprint(fixture)
        with self.assertRaisesRegex(ValueError, "fixture"):
            check.summarize(self.run_data)

    def test_request_order_and_results(self):
        rows = self.run_data["trials"]
        self.invalid(["trials"], rows[:-1], rows[::-1], rows + [rows[-1]])
        self.invalid(["trials", 0, "case"], True, 2)
        self.invalid(["trials", 0, "selected"], None)
        self.invalid(["trials", 1, "model_request"], True, 2, 1.0)
        self.invalid(["trials", 1, "outcome"], "missed_target")
        self.invalid(["trials", 2], dict(rows[2], model_request=1))
        self.invalid(["trials", 3, "repeated_prompt"], True, 0)
        self.invalid(["trials", 4, "repeated_prompt"], False)
        self.invalid(["trials", 4, "selected"], "Mischen")

    def test_scores_confidence_margin_and_unique_winner(self):
        self.invalid(["min_confidence"], 1, True, -1, float("nan"))
        self.invalid(["min_margin"], 1, 1.1, None)
        self.invalid(["trials", 1, "probabilities"], dict(A=0, B=1, C=0), dict(A=0, B=True, C=0, NONE=0),
                     dict(A=.2, B=.9, C=0, NONE=0), dict(A=1, B=0, C=0, NONE=0))
        self.invalid(["trials", 1, "raw_choice"], "D", "NONE")
        self.invalid(["trials", 1, "threshold_passed"], False, 1)
        case = check.bench.CASES[0]
        row = dict(raw_choice="B", probabilities=dict(A=.45, B=.55, C=0, NONE=0), threshold_passed=False)
        self.assertIsNone(check.selection(row, case, .5, .15))
        row["probabilities"].update(A=.5, B=.5)
        self.assertIsNone(check.selection(row, case, 0, 0))

    def test_clocks_first_inference_and_summaries(self):
        self.invalid(["trials", 0, "elapsed_ms"], False, 0, -1, 0.0000001, float("inf"), "0.1")
        self.invalid(["trials", 1, "elapsed_ms"], 120.0)
        self.invalid(["first_inference", "case"], True, 2)
        self.invalid(["first_inference", "method"], "exact")
        self.invalid(["summary", "model", "model_calls"], 11)
        self.invalid(["summary", "exact", "wrong_actions"], False, 1)
        self.invalid(["summary", "hybrid", "median_ms"], 81.3)

    def test_corrupt_json_reports_no_results(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            path.write_text('{"model":"private","model":"other"}', encoding="utf-8")
            out, errors = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(errors), self.assertRaises(SystemExit) as failure:
                check.main(["--local", str(path)])
        self.assertNotEqual(failure.exception.code, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("Duplicate", errors.getvalue())
        self.assertNotIn("private", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
