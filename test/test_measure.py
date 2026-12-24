"""Verify aggregate benchmark output without using a model or the desktop."""
import asyncio
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_measure as measure
from skydive_pipeline import learning


class MeasurementTests(unittest.TestCase):
    def test_index_reports_counts_without_app_names(self):
        names = ["Local drawing program", "Private editor"]
        items = {str(i):dict(name=n) for i,n in enumerate(names)}
        answers = [dict(unique=True,matches=[r]) for r in items.values()]
        with patch.object(learning,"_index",return_value=({"items":items},)), \
                patch.object(learning,"find",side_effect=answers):
            result = measure.index(2)
        self.assertEqual(result["matched_top_three"],2)
        self.assertFalse(any(n in json.dumps(result) for n in names))

    def test_unavailable_service_hides_error_text(self):
        async def fail(*args):
            raise ValueError("private endpoint credentials")
        output = io.StringIO()
        with patch.object(measure, "choices", fail), redirect_stdout(output):
            self.assertEqual(measure.main(["choices"]),1)
        self.assertEqual(json.loads(output.getvalue())["error_type"], "ValueError")
        self.assertNotIn("private endpoint",output.getvalue())

    def test_sixteen_questions_and_serial_baseline(self):
        calls = []
        class Stub:
            settings = SimpleNamespace(live=SimpleNamespace(parallel=8))
            endpoint = SimpleNamespace(protocol="decide")

            async def decide(self, questions, *, text):
                calls.append(len(questions))
                return [SimpleNamespace(choice=q.options[int(q.name[4:])]) for q in questions]

        bridge = SimpleNamespace(SkyUseDecider=Stub)
        spec = SimpleNamespace(Question=lambda name, kind, prompt, options: SimpleNamespace(name=name,options=options))
        with patch.dict(sys.modules, {"skyuse_decision_bridge":bridge, "freefall.decide":spec}):
            output = asyncio.run(measure.choices(16,True))
            with self.assertRaises(ValueError):
                asyncio.run(measure.choices(17))
        self.assertEqual(calls, [1]*16+[16])
        self.assertEqual([output[k]["correct"] for k in ("serial","grouped")], [16,16])
        self.assertEqual(output["parallel_limit"],8)
        self.assertNotIn("Amber",json.dumps(output))


if __name__ == "__main__":
    unittest.main()
