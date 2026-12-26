"""Recalculate the archived advice trial and corrupt isolated copies. No live imports."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from decimal import Decimal
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
import check_advice as check


class AdviceTests(unittest.TestCase):
    def setUp(self):
        self.trial = json.loads(check.ARCHIVE.read_text(encoding="utf-8"))

    def invalid(self, path, *values):
        for value in values:
            with self.subTest(path=path, value=value):
                record = deepcopy(self.trial)
                item = record
                for key in path[:-1]:
                    item = item[key]
                item[path[-1]] = value
                with self.assertRaises(ValueError):
                    check.summarize(record)

    def test_archive_cycles_do_not_count_decision_twice(self):
        summary = check.results()
        self.assertEqual(summary["dataset"], "archive")
        self.assertEqual(summary["receipts"], 28)
        paired = summary["matched"]
        self.assertEqual((paired["pairs"], paired["direct_faster"]), (14, 14))
        self.assertEqual(paired["direct_median_ms"], Decimal("204.798"))
        self.assertEqual(paired["assisted_median_ms"], Decimal("402.8625"))
        self.assertEqual(round(paired["assisted_over_direct"], 3), Decimal("1.967"))
        self.assertEqual(paired["median_paired_extra_ms"], Decimal("199.1585"))
        self.assertEqual([(o["first"], o["pairs"]) for o in summary["by_order"]],
                         [("direct", 7), ("assisted", 7)])
        advice = summary["assisted"]
        self.assertEqual(advice["first_decision_ms"], Decimal("658.8"))
        self.assertEqual(advice["decision_median_ms"], Decimal("192.75"))
        self.assertEqual(advice["observe_median_ms"], Decimal("199.405"))
        self.assertEqual(summary["negative_controls"]["states"], {"SAFETY_BLOCK": 7})

    def test_checksum_boundary_and_local_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trial.json"
            path.write_text(check.ARCHIVE.read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n")
            output = StringIO()
            with redirect_stdout(output):
                check.main(["--local", str(path)])
            result = json.loads(output.getvalue())
            self.assertEqual(result["dataset"], "local_unverified")
            self.assertEqual(result["report_sha256"], check.ARCHIVE_SHA256)
            path.write_text(json.dumps(self.trial), encoding="utf-8")
            with patch.object(check, "ARCHIVE", path), self.assertRaisesRegex(ValueError, "checksum"):
                check.results()
            with patch.object(check, "SOURCE", path), self.assertRaisesRegex(ValueError, "checksum"):
                check.results()
            path.write_text('{"model":"private","model":"other"}', encoding="utf-8")
            error, output = StringIO(), StringIO()
            with redirect_stdout(output), redirect_stderr(error), self.assertRaises(SystemExit) as ended:
                check.main(["--local", str(path)])
            self.assertNotEqual(ended.exception.code, 0)
            self.assertIn("Duplicate", error.getvalue())
            self.assertNotIn("private", error.getvalue())
            self.assertEqual(output.getvalue(), "")

    def test_wrong_binding_or_source(self):
        self.invalid(["source_sha256"], "0"*64, "../example", None)
        self.invalid(["model_input"], "image", "mixed")
        self.invalid(["method"], "unrelated")
        self.invalid(["protocol"], "remote", "", None)
        self.invalid(["model"], "", "https://example.invalid", "alias:cloud", "alias\n")
        self.invalid(["system"], "Linux")
        self.invalid(["machine"], "unknown")
        self.invalid(["rows", 7], dict(self.trial["rows"][7], model="changed"))

    def test_impossible_clocks(self):
        for path in (["start_session_ms"], ["first_inspect_ms"], ["rows", 0, "action_ms"],
                     ["rows", 0, "state_ms"], ["rows", 7, "observe_ms"],
                     ["negative_controls", 0, "decision_ms"], ["receipts", 0, "ms"]):
            self.invalid(path, 0, True, None, "99", -1, float("nan"), float("inf"), .0001)
        self.invalid(["rows", 7, "decision_ms"], 666)
        self.invalid(["negative_controls", 0, "decision_ms"], 192)
        self.invalid(["receipts", 1, "ms"], 1000, 1590)
        self.invalid(["negative_controls", -1, "observe_ms"], 149000)

    def test_mismatch_and_incomplete_evidence(self):
        for section in ("rows", "negative_controls", "receipts"):
            sequence = self.trial[section]
            self.invalid([section], sequence[:-1], sequence + [sequence[-1]], sequence[::-1])
        self.invalid(["rows", 0, "block"], True, 4)
        self.invalid(["rows", 0, "mode"], "assisted")
        self.invalid(["rows", 7, "order"], 2, 1.0)
        self.invalid(["rows", 14, "position"], 7)
        self.invalid(["rows", 17, "cue"], "Copper")
        self.invalid(["rows", 7, "state"], "WAIT", "UNKNOWN")
        self.invalid(["rows", 7, "accepted"], False, 1)
        self.invalid(["rows", 0], dict(self.trial["rows"][0], decision_ms=1))
        self.invalid(["receipts", 0, "event"], "Eingabe", "Copper")
        self.invalid(["negative_controls", 0, "cue"], "Nord", "Plum")
        self.invalid(["negative_controls", 0], dict(self.trial["negative_controls"][0], action_ms=1))

    def test_real_veto_has_no_click_and_only_complete_pairs_enter_latency(self):
        row = self.trial["rows"][7]
        row.update(accepted=False, state="WAIT")
        del row["action_ms"], row["state_ms"]
        with self.assertRaises(ValueError):
            check.summarize(self.trial)  # There is still an application event for the vetoed click.
        del self.trial["receipts"][7]
        self.trial["negative_controls"][0]["state"] = "ACT"
        result = check.summarize(self.trial)
        self.assertEqual(result["receipts"], 27)
        self.assertEqual(result["assisted"]["abstentions"], 1)
        self.assertEqual(result["assisted"]["first_decision_ms"], Decimal("658.8"))
        self.assertEqual([o["pairs"] for o in result["by_order"]], [6, 7])
        self.assertEqual(result["matched"]["direct_median_ms"], Decimal("203.137"))
        self.assertEqual(result["negative_controls"]["act"], 1)
        self.assertEqual(result["negative_controls"]["clicks"], 0)

    def test_all_vetoed_has_coverage_but_no_latency_ratio(self):
        for row in self.trial["rows"][7:21]:
            row.update(accepted=False, state="REPLAN")
            del row["action_ms"], row["state_ms"]
        del self.trial["receipts"][7:21]
        result = check.summarize(self.trial)
        self.assertEqual(result["assisted"]["abstentions"], 14)
        self.assertEqual(result["matched"]["pairs"], 0)
        self.assertIsNone(result["matched"]["assisted_over_direct"])


if __name__ == "__main__":
    unittest.main()
