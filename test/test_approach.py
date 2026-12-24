"""A moving instrument handle with lagged translation and independent motion cues."""
from pathlib import Path
import sys
import unittest

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.steering import VisualServo


class ApproachTests(unittest.TestCase):
    size=(640,280)
    keys=("a","d","f","r")

    def controller(self):
        return VisualServo(self.size,dict(axis="angle",origin=[250,500],
            negative="a",positive="d",approach="f",separate="r"),self.keys)

    def image(self,x,tx,ty=140,visible=True,near=None):
        image=Image.new("RGBA",self.size,"#11192a")
        draw=ImageDraw.Draw(image)
        if visible:
            draw.polygon([(x+20,140),(x-11,130),(x-6,140),(x-11,150)],fill="#fae783")
        draw.ellipse((tx-13,ty-13,tx+13,ty+13),fill="#4986ec")
        if near is not None:
            draw.rectangle((near-10,134,near+10,146),fill="#f5a441")
        return bytearray(image.tobytes("raw","BGRA"))

    def test_inertia_requires_observation_before_more_forward_input(self):
        servo=self.controller()
        # A carriage starts moving only after a short response delay.
        # The target recedes. The carriage may not coast into the target.
        v=0.
        x=160.
        pending=[0,0,0,0]
        motion=[]
        for i in range(60):
            v=.98*v+pending.pop(0)*32.
            x+=v/40.
            t=i/40.
            servo.observe(self.image(round(x),485+2*i),t)
            out=servo.act(self.keys,t)
            motion.append("f" in out)
            pending.append(int("f" in out))
            self.assertTrue(set(out)<=set(self.keys))
            self.assertFalse({"f","r"}<=set(out))
        self.assertIn(True,motion)
        self.assertGreater(x,180.)
        starts=[i for i,x in enumerate(motion) if x and (not i or not motion[i-1])]
        self.assertTrue(all(b-a>=5 for a,b in zip(starts,starts[1:])),starts)
        self.assertLessEqual(max(map(len,"".join("1" if p else " " for p in motion).split())),3)
        self.assertLess(x,361.)

    def test_observe_a_converging_contour_before_applying_forward_pressure(self):
        servo=self.controller()
        states=[]
        for i in range(15):
            t=i/40
            servo.observe(self.image(160,441-i*5),t)
            states.append(servo.act(self.keys,t))
        self.assertFalse(any("f" in state for state in states),states)

    def test_no_forward_when_marker_is_lost_or_permission_is_revoked(self):
        servo=self.controller()
        for i in range(25):
            t=i/40
            seen=not 8<=i<=14
            state=servo.observe(self.image(160,451+2*i,visible=seen),t)
            permitted=self.keys if i<15 else ("a","d","r")
            out=servo.act(permitted,t)
            if not seen:
                self.assertFalse(state["marker_visible"])
                self.assertFalse(out)
            if i>=15:
                self.assertNotIn("f",out)


if __name__=="__main__":unittest.main()
