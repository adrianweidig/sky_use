"""A decision about the old view cannot resume an input after a visual break."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.control import LabelMonitor


class RecheckTests(unittest.TestCase):
    def monitor(self,ocr=True):
        self.text=[]
        engine=SimpleNamespace(norm=str.lower,native=lambda *a,**kw:{"targets":[
            {"label":s} for s in self.text]})
        return LabelMonitor(engine,lambda:True,[([0,0,80,40],["Done"],"goal")] if ocr else [])

    def test_require_both_new_classification_and_new_text_check(self):
        monitor=self.monitor()
        monitor.track(True,1.)
        self.assertTrue(monitor.ready(1.))
        monitor.track(False,1.04)
        monitor.track(False,1.29)
        self.assertTrue(monitor.wake.is_set())
        with patch("skydive_pipeline.control.clock",return_value=1.30):monitor.scan()
        monitor.track(True,1.35)
        self.assertFalse(monitor.ready(1.36))  # Still need a scan of the new view.
        with patch("skydive_pipeline.control.clock",return_value=1.39):monitor.scan()
        self.assertFalse(monitor.ready(1.30))
        self.assertTrue(monitor.ready(1.35))
        self.assertEqual(monitor.rechecks,1)

    def test_short_loss_needs_no_extra_scan(self):
        monitor=self.monitor()
        monitor.track(True,1.)
        monitor.track(False,1.03)
        monitor.track(True,1.09)
        self.assertTrue(monitor.ready(1.))
        self.assertFalse(monitor.wake.is_set())

    def test_active_text_has_a_deadline_and_can_be_lost_during_motion(self):
        self.text=["READY"]
        engine=SimpleNamespace(norm=str.lower,native=lambda *a,**kw:{"targets":[
            {"label":s} for s in self.text]})
        monitor=LabelMonitor(engine,lambda:True,[([0,0,80,40],["Ready"],"active")])
        with patch("skydive_pipeline.control.clock",return_value=1.25):monitor.scan()
        with patch("skydive_pipeline.control.clock",return_value=2.24):
            self.assertIsNone(monitor.check())
            self.assertAlmostEqual(monitor.active_until,2.25)
        with patch("skydive_pipeline.control.clock",return_value=2.25):
            self.assertEqual(monitor.check(),("active_label_timeout",None))
        other=LabelMonitor(engine,lambda:True,[([0,0,80,40],["Ready"],"active")])
        other.scan()
        self.text=["WAIT"]
        other.scan()
        self.assertEqual(other.check(),("active_label_missing",None))

    def test_interruption_without_text_regions_still_expires_old_image(self):
        monitor=self.monitor(False)
        monitor.track(True,1.)
        monitor.track(False,1.03)
        monitor.track(True,1.43)
        self.assertFalse(monitor.ready(1.20))
        self.assertTrue(monitor.ready(1.43))
        self.assertFalse(monitor.wake.is_set())

    def test_goal_in_new_view_remains_terminal(self):
        monitor=self.monitor()
        monitor.track(True,1.)
        monitor.track(False,1.03)
        monitor.track(True,1.43)
        self.text=["Done"]
        monitor.scan()
        self.assertEqual(monitor.check(),("goal","Done"))
        self.assertFalse(monitor.ready(1.64))


if __name__=="__main__":unittest.main()
