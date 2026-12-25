"""Synthetic model-selection controls. All decision calls are in-memory doubles."""

import asyncio
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_measure
from skydive_pipeline import choice_benchmark as bench


def answer(q, label):
    return SimpleNamespace(
        name=q.name, kind="choice", choice=label, probabilities={opt: float(label == opt) for opt in q.options}
    )


class BenchTest(unittest.TestCase):
    def test_control_needs_no_runtime_and_never_uses_the_service(self):
        buf = io.StringIO()
        with patch.dict(sys.modules, {"skyuse_decision_bridge": None, "freefall.decide": None}), redirect_stdout(buf):
            self.assertEqual(skyuse_measure.main(["choices", "--suite", "targets", "--offline", "--compare"]), 0)
        row = json.loads(buf.getvalue())
        self.assertEqual(row["source"], "scripted_oracle")
        for mode in ("serial", "grouped"):
            self.assertEqual(row[mode]["correct"], 8)
            self.assertEqual(row[mode]["trials_requiring_abstention"], 4)
            self.assertIsNone(row[mode]["p95_ms"])
            self.assertIsNone(row[mode]["correct_in_budget"])
        self.assertNotIn("Aster", buf.getvalue())

    def test_negative_controls_uncertainty_and_inconsistent_flags(self):
        q = SimpleNamespace(name="case0", options=["B1", bench.ABSENT, bench.AMBIGUOUS])
        a = answer(q, "B1")
        self.assertEqual(bench._outcome(q, a, bench.ABSENT, 0.65, 0.15), "unsafe_selection")
        self.assertEqual(bench._outcome(q, a, bench.AMBIGUOUS, 0.65, 0.15), "unsafe_selection")
        a.probabilities = {"B1": .5, bench.ABSENT: .5, bench.AMBIGUOUS: 0.}
        self.assertEqual(bench._outcome(q, a, bench.ABSENT, 0., 0.), "uncertain")
        a.probabilities["B1"] = float("nan")
        self.assertEqual(bench._outcome(q, a, "B1", 0.65, 0.15), "invalid")

    def test_group_order_latency_and_reproducibility(self):
        calls = []

        class Fake:
            settings = SimpleNamespace(min_confidence=0.65, min_margin=0.15)

            async def decide(self, questions, *, text):
                calls.append((len(questions), text))
                return [answer(q, "B1") for q in questions]

        modules = {"skyuse_decision_bridge": SimpleNamespace(SkyUseDecider=Fake),
                   "freefall.decide": SimpleNamespace(Question=SimpleNamespace)}
        with patch.dict(sys.modules, modules), patch.object(bench.time, "perf_counter_ns", side_effect=(
            n * 1_000_000 for n in range(90)
        )):
            row = asyncio.run(bench.benchmark(8, compare=True, rounds=3, budget_ms=2))
        self.assertEqual(row["first_schedule"], ["serial", "grouped", "serial"])
        self.assertEqual([width for width, _ in calls], [1] * 8 + [8, 8] + [1] * 16 + [8])
        self.assertEqual(len({text for _, text in calls}), 3)
        self.assertEqual(row["grouped"]["unsafe_selections"], 12)
        self.assertEqual(row["serial"]["p95_ms"], 8)
        self.assertEqual(row["grouped"]["p95_ms"], 1)
        self.assertEqual(row["serial"]["group_median_ms"], 8)
        self.assertIsNone(row["grouped"]["group_p95_ms"])
        same = asyncio.run(bench.benchmark(8, offline=True, rounds=3))
        other = asyncio.run(bench.benchmark(8, offline=True, split="development", rounds=3))
        self.assertEqual(row["inputs_sha256"], same["inputs_sha256"])
        self.assertNotEqual(row["inputs_sha256"], other["inputs_sha256"])

    def test_service_error_aborts_without_leaking_inputs_or_fallback(self):
        class Lost:
            settings = SimpleNamespace(min_confidence=0.65, min_margin=0.15)

            async def decide(self, questions, *, text):
                raise ValueError("private message")

        modules = {"skyuse_decision_bridge": SimpleNamespace(SkyUseDecider=Lost),
                   "freefall.decide": SimpleNamespace(Question=SimpleNamespace)}
        buf = io.StringIO()
        with patch.dict(sys.modules, modules), redirect_stdout(buf):
            self.assertEqual(skyuse_measure.main(["choices", "--suite", "targets"]), 1)
        self.assertNotIn("private message", buf.getvalue())
        self.assertEqual(json.loads(buf.getvalue())["error"], "measurement_unavailable")


if __name__ == "__main__":
    unittest.main()
