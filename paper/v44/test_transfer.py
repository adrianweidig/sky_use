"""Offline tests of the frozen language schedule and simulated answer records."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from itertools import permutations
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import transfer


def report(items, *, errors=False):
    """Generate deterministic scores and route times without running the recorder."""
    bench = transfer.bench
    fixture = transfer.fixture_for(items)
    rows = []
    calls = 0
    for number, (task, rotation, case) in enumerate(items, 1):
        seen = False
        for method in bench.ORDERS[(number - 1) % len(bench.ORDERS)]:
            row = dict(case=number, method=method, elapsed_ms=number + 200 * bench.METHODS.index(method))
            choice = case.expected if case.kind == "exact" else None
            if method == "model" or (method == "hybrid" and case.kind != "exact"):
                choice = case.expected
                if errors and method == "model":
                    if (case.language, task, rotation) == ("de", 3, 1):
                        choice = None  # One miss in an otherwise correct triplet.
                    if (case.language, task) == ("fr", 4):
                        choice = case.labels[-rotation]  # Same wrong label at three positions.
                if errors and (method, case.language, task) == ("hybrid", "pt", 6):
                    choice = case.labels[0]  # Same key, three distinct wrong labels.
                key = "NONE" if choice is None else bench.KEYS[case.labels.index(choice)]
                calls += 1
                row.update(raw_choice=key, probabilities={k: int(k == key) for k in bench.KEYS},
                           threshold_passed=True, model_request=calls, repeated_prompt=seen)
                seen = True
            if choice is None:
                outcome = "safe_abstention" if case.expected is None else "missed_target"
            else:
                outcome = "correct_action" if choice == case.expected else "wrong_action"
            rows.append(dict(row, selected=choice, outcome=outcome))
    summary = {m: bench._summary([r for r in rows if r["method"] == m]) for m in bench.METHODS}
    return dict(method=bench.METHOD, skyuse_version="4.4.0", model="custom-local", protocol="systemone",
                checkpoint=None, min_confidence=.65, min_margin=.15, trials=rows, summary=summary,
                first_inference=dict(case=1, method="model", elapsed_ms=201),
                scope="Synthetic text choices", timing="Synthetic times", repetition="Independent requests",
                fixture_sha256=transfer.fingerprint(fixture), **fixture)


class TransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = tuple(transfer.schedule())

    def setUp(self):
        guard = patch.object(transfer.bench, "benchmark", side_effect=AssertionError("live run"))
        guard.start()
        self.addCleanup(guard.stop)

    def test_schedule_balances_orders_and_request_priority(self):
        self.assertEqual(len(self.items), 168)
        self.assertEqual(transfer.fingerprint(transfer.fixture_for(self.items)), transfer.FIXTURE_SHA256)
        orders, first = defaultdict(Counter), Counter()
        for i, (_, _, case) in enumerate(self.items):
            order = transfer.bench.ORDERS[i % 6]
            orders[order][case.kind == "exact"] += 1
            if case.kind != "exact":
                first[next(m for m in order if m != "exact")] += 1
        self.assertEqual(set(orders), set(permutations(("exact", "model", "hybrid"))))
        for counts in orders.values():
            self.assertEqual(counts, {True: 7, False: 21})
        self.assertEqual(first, {"model": 63, "hybrid": 63})

    def test_every_label_visits_every_position_with_the_same_answer(self):
        groups = defaultdict(list)
        for task, rotation, case in self.items:
            groups[case.language, task].append((rotation, case))
        self.assertEqual(set(groups), {(lang, t) for lang in ("en", "de", "es", "it", "fr", "pt", "zh")
                                       for t in range(1, 9)})
        for (_, task), group in groups.items():
            self.assertEqual(sorted(r for r, _ in group), [0, 1, 2])
            base = dict(group)[0]
            kind, gold = transfer.KEY[task - 1]
            for rotation, case in group:
                self.assertEqual((case.kind, case.goal), (kind, base.goal))
                self.assertEqual(case.labels, base.labels[rotation:] + base.labels[:rotation])
                self.assertEqual(case.expected, None if gold is None else base.labels[gold])
            for label in base.labels:
                self.assertEqual(sorted(c.labels.index(label) for _, c in group), [0, 1, 2])

    def test_rotated_correct_choices_and_nearest_rank_p95(self):
        result = transfer.summarize(report(self.items), self.items)
        self.assertEqual((result["trials"], result["model_calls"], result["repeated_calls"]), (504, 294, 126))
        self.assertEqual(result["case_counts"], dict(exact=42, semantic=63, absent=42, ambiguous=21))
        for language in transfer.LANGUAGES:
            self.assertEqual(result["by_language"][language], dict(exact=15, model=24, hybrid=24))
        for method, groups, p95 in (("exact", 35, 160), ("model", 56, 360), ("hybrid", 56, 560)):
            totals = result["summary"][method]
            self.assertEqual((totals["consistent_correct"], totals["p95_ms"]), (groups, p95))
            self.assertEqual(totals["changed_selection"], [])

    def test_consistent_wrong_label_and_changing_selection_are_distinct(self):
        result = transfer.summarize(report(self.items, errors=True), self.items)
        model, hybrid = (result["summary"][m] for m in ("model", "hybrid"))
        self.assertEqual((model["consistent_correct"], model["changed_selection"]), (54, ["de/3"]))
        self.assertEqual((model["missed_targets"], model["wrong_actions"]), (1, 3))
        self.assertEqual((hybrid["consistent_correct"], hybrid["changed_selection"]), (55, ["pt/6"]))
        self.assertEqual(result["by_language"]["fr"]["model"], 21)
        self.assertEqual(result["by_language"]["de"]["model"], 23)
        self.assertEqual(result["by_language"]["pt"]["hybrid"], 21)

    def test_wrong_group_ids_fail_even_with_the_original_questions(self):
        run = report(self.items)
        task, rotation, case = self.items[0]
        for ids in ((task % 8 + 1, rotation), (task, (rotation + 1) % 3)):
            with self.subTest(ids=ids):
                altered = ((*ids, case),) + self.items[1:]
                self.assertEqual(transfer.fingerprint(transfer.fixture_for(altered)), run["fixture_sha256"])
                with self.assertRaises(ValueError):
                    transfer.summarize(run, altered)

    def test_manipulated_records_fail_and_restore_the_original_tables(self):
        source = report(self.items)
        cases, fixture = transfer.bench.CASES, transfer.scorer.FIXTURE
        for field in ("fixture", "order", "missing", "score", "repetition", "summary", "first"):
            with self.subTest(field=field):
                run = deepcopy(source)
                rows = run["trials"]
                if field == "fixture":
                    run["cases"][0]["labels"] = list(reversed(run["cases"][0]["labels"]))
                    run["fixture_sha256"] = transfer.fingerprint({k: run[k] for k in transfer.scorer.FIXTURE})
                elif field == "order":
                    rows[0], rows[1] = rows[1], rows[0]
                elif field == "missing":
                    rows.pop()
                elif field == "score":
                    rows[1]["probabilities"][rows[1]["raw_choice"]] = 0
                elif field == "repetition":
                    rows[1]["repeated_prompt"] = True
                elif field == "summary":
                    run["summary"]["hybrid"]["model_calls"] += 1
                else:
                    run["first_inference"]["elapsed_ms"] += 1
                with self.assertRaises(ValueError):
                    transfer.summarize(run, self.items)
                self.assertIs(transfer.bench.CASES, cases)
                self.assertIs(transfer.scorer.FIXTURE, fixture)

    def test_valid_local_scores_cannot_replace_the_archive(self):
        out = StringIO()
        with patch.object(transfer, "read", return_value=report(self.items, errors=True)):
            with self.assertRaisesRegex(ValueError, "checksum"):
                transfer.main([])
            with redirect_stdout(out):
                transfer.main(["--local", "synthetic.json"])
        self.assertEqual(json.loads(out.getvalue())["dataset"], "local_unverified")


if __name__ == "__main__":
    unittest.main()
