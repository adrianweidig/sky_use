"""Clock arithmetic on synthetic observations only."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"benchmarks"))
from measure_latency import elapsed_age_ms


class AgeTests(unittest.TestCase):
    def test_long_gap_gets_its_full_duration(self):
        # Age rises from 0.1 to 0.11, then from 0.1 to 1.09 seconds.
        result=elapsed_age_ms([(10.10,10.),(10.11,10.01),(11.10,11.)])
        self.assertEqual(result,{"p50":590.,"p95":1040.,"mean":590.1})

    def test_instantaneous_arrivals_and_short_series(self):
        self.assertEqual(elapsed_age_ms([(0.1,0.)]),{})
        self.assertEqual(elapsed_age_ms([(0.1,0.),(.1,.05)]),{})
        self.assertEqual(elapsed_age_ms([(0.1,0.),(.1,.05),(.3,.2)]),
                         {"p50":150.,"p95":240.,"mean":150.})

    def test_reject_out_of_order_or_nonfinite(self):
        for r in [[(.3,.2),(.4,.1)],[(.3,.1),(.2,.2)],[(.3,.1),(.4,.5)],
                  [(.3,.1),(.4,float("nan"))]]:
            with self.assertRaises(ValueError):elapsed_age_ms(r)


if __name__=="__main__":unittest.main()
