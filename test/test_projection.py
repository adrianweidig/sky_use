"""Time of arrival and view bounds for generic delayed visual feedback."""
from pathlib import Path
from math import hypot
from types import SimpleNamespace
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import steering


class ProjectionTests(unittest.TestCase):
    def controller(self):
        ctrl=steering.VisualServo((800,600),dict(axis="angle",origin=[500,500],
            negative="b",positive="n",separate="r"),("b","n","r"))
        ctrl.reference=(40.,)
        ctrl.last_angle=0.
        ctrl.flow.extend([300.]*5)
        return ctrl,SimpleNamespace(id=1,x=400.,y=300.,settled=True,scale=40.)

    def obj(self,key,dx,dy,vx,vy):
        return SimpleNamespace(id=key,x=400.+dx,y=300.+dy,vx=vx,vy=vy,
            w=28,h=28,scale=39.,seen=9,edge=False,travel=43.,settled=False,anisotropy=.32)

    def test_prefers_reachable_marker_to_closer_departing_marker(self):
        for velocity in (240.,340.):
            with self.subTest(velocity=velocity):
                ctrl,m=self.controller()
                departing=self.obj(2,118,0,velocity,0)
                usable=self.obj(3,119,-136,12,24)
                ctrl._aim(m,[departing],0.)
                self.assertIs(ctrl.target,departing)
                ctrl._aim(m,[departing,usable],.03)
                self.assertIs(ctrl.target,usable)

    def test_rapid_crossing_uses_first_arrival(self):
        ctrl,m=self.controller()
        crossing=self.obj(2,72,5,0,256)
        ctrl._aim(m,[crossing],0.)
        # For a lateral sweep, the angle needed for alignment satisfies this
        # exact kinematic relation after the measured input delay.
        from math import cos,sin
        lag=ctrl.model.delay*.65
        t=72/(300*cos(ctrl.error))
        self.assertAlmostEqual(300*sin(ctrl.error)*t,5+256*(t+lag),places=4)

    def test_incoming_faster_than_response_keeps_earliest_solution(self):
        for velocity in (-469.,-300.,-299.,245.):
            t=steering.arrival(100,0,velocity,0,300,.04)
            self.assertAlmostEqual(t,(100+300*.04)/(300-velocity))
            self.assertAlmostEqual(hypot(100+velocity*t,0),300*(t-.04))
        self.assertIsNone(steering.arrival(80,0,300,0,300,.04))
        self.assertIsNone(steering.arrival(80,0,0,350,300,.03))
        self.assertIsNone(steering.arrival(80,0,0,0,0,.03))

    def test_actual_incoming_contour_still_precedes_aligned_marker(self):
        ctrl,m=self.controller()
        aligned=self.obj(2,100,0,10,0)
        incoming=self.obj(3,-94,0,348,0)
        ctrl._aim(m,[aligned,incoming],0.)
        self.assertIs(ctrl.target,incoming)
        self.assertGreater(abs(ctrl.error),3.1)


if __name__=="__main__":unittest.main()
