"""Check the public pairs offline without replaying any benchmark."""
from copy import deepcopy
import json
from pathlib import Path
from statistics import median
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import benchmark_data as data


class BenchmarkDataTests(unittest.TestCase):
    def test_published_pairs(self):
        samples = data.series()
        self.assertEqual({key: len(rows) for key, rows in samples.items()},
                         {"click": 14, "advice": 14, "speech": 24})
        for name, first, medians in (
            ("click", (154.297, 329.981), (152.9875, 288.6385)),
            ("advice", (238.617, 856.26), (204.798, 402.8625)),
            ("speech", (896.8, 1083.46), (882.7, 995.7)),
        ):
            pairs = samples[name]
            self.assertEqual(pairs[0], first)
            self.assertTrue(all(type(a) is type(b) is float and 0 < a < b for a, b in pairs))
            for col, expected in zip(zip(*pairs), medians, strict=True):
                self.assertAlmostEqual(median(col), expected, delta=.05 if name == "speech" else 1e-6)

    def test_whitepaper_table_j1(self):
        from decimal import Decimal
        from benchmark_page import number
        pairs = [(Decimal(str(a)), Decimal(str(b))) for a, b in data.series()["speech"]]
        tex = (data.ROOT / "paper/recognition.tex").read_text(encoding="utf-8")
        for voice, rows in (("M5", pairs[:12]), ("F5", pairs[12:]), ("Pooled", pairs)):
            first, second = map(median, zip(*rows))
            savings = [b - a for a, b in rows]
            times = [number(value, "en") for value in (second, first, median(savings))]
            span = "--".join(number(value, "en") for value in (min(savings), max(savings)))
            self.assertIn(" & ".join([voice, str(len(rows)), *times, span]) + r"\\", tex)

    def test_reject_mismatched_questions_and_audio(self):
        reader, seq = (json.loads((data.RESULTS / f"spoken-{key}-4.6.1.json").read_bytes())
                       for key in ("reader", "questions"))
        for key in ("slot", "language", "prompt", "expected", "pcm_sha256"):
            altered = deepcopy(seq)
            altered["trials"][0][key] = "0" * 64
            with self.subTest(key=key), self.assertRaises(ValueError):
                data._speech(reader, altered)
        for report in (reader, seq):
            report["trials"][1]["pcm_sha256"] = report["trials"][0]["pcm_sha256"]
        with self.assertRaisesRegex(ValueError, "duplicate PCM"):
            data._speech(reader, seq)


if __name__ == "__main__":
    unittest.main()
