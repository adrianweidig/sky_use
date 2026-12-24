"""A moving panel can contain blinking guides and temporarily missing ticks."""
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.steering import VisualServo


class ContactHistory(unittest.TestCase):
    def risk(self,history,vx,width=10):
        servo=VisualServo((640,480),dict(axis="angle",origin=[500,500],
            negative="j",positive="k",separate="r"),("j","k","r"))
        servo.reference=(40.,)
        servo.last_angle=0.
        m=SimpleNamespace(x=320.,y=240.,settled=True,id=1,scale=40.)
        obj=SimpleNamespace(x=m.x+history[-1][1],y=m.y,vx=vx,vy=0.,scale=width,w=width,h=6,
            settled=False,id=2,travel=64.,anisotropy=.93,edge=False,seen=31,
            points=[(1.+dt,m.x+x,m.y) for dt,x in history])
        servo._aim(m,[obj],1.)
        return servo.alert

    def test_old_track_reappearing_as_two_displaced_ticks(self):
        # The identifier survived a gap. Only the last two samples describe
        # the new object, which has not actually approached the pointer.
        self.assertFalse(self.risk([(-.22,66),(-.035,30),(0.,30)],-150.))

    def test_nearby_status_glint_has_no_exterior_path(self):
        self.assertFalse(self.risk([(-.11,21),(-.06,22),(0.,19)],-19.))

    def test_oscillating_pattern_is_not_an_incoming_component(self):
        self.assertFalse(self.risk([(-.13,52),(-.095,18),(-.06,45),(-.03,13),(0.,32)],-138.))

    def test_consistent_slow_and_fast_arrivals_including_short_dropout(self):
        self.assertTrue(self.risk([(-.16,30),(-.12,28),(-.045,24),(0.,22)],-50.))
        self.assertTrue(self.risk([(-.071,73),(-.034,57),(0.,42)],-430.))


if __name__=="__main__":unittest.main()
