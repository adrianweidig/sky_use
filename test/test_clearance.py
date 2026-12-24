"""Move a directed handle out of the way of a crossing sweep."""
import sys
import unittest
from pathlib import Path
from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.steering import VisualServo


class ClearanceTests(unittest.TestCase):
    size=(640,440)
    keys=("a","d","f","r")
    setup=dict(axis="angle",negative="a",positive="d",separate="r",clearance="f",origin=[500,500])

    def image(self,x,y,offset=0):
        im=Image.new("RGBA",self.size,"#faf5ee")
        draw=ImageDraw.Draw(im)
        draw.polygon([(340+offset,220),(309+offset,210),(314+offset,220),(309+offset,230)],fill="#315390")
        draw.rounded_rectangle((x-6,y-9,x+6,y+9),3,fill="#af3055")
        return bytearray(im.tobytes("raw","BGRA"))

    def test_only_act_early_on_a_closing_path(self):
        for x,dy,expected in [(314,5,True),(368,5,False),(314,-5,False)]:
            s=VisualServo(self.size,self.setup,self.keys)
            pulses=[]
            for i in range(19):
                t=i/40
                s.observe(self.image(x,(35 if dy>0 else 144)+i*dy),t)
                self.assertNotIn("f",s.plan(("a","d","r"),t))
                emitted=s.act(self.keys,t)
                self.assertNotIn("r",emitted)
                pulses.append("f" in emitted)
            self.assertEqual(any(pulses),expected,(x,dy,pulses))
            self.assertLessEqual(max(map(len,"".join("1" if p else " " for p in pulses).split()),default=0),5)
            self.assertEqual(s.report()["clearance_pulses"]>0,expected)

    def test_forward_pressure_needs_transverse_orientation(self):
        s=VisualServo(self.size,self.setup,self.keys)
        plans=[]
        for i in range(14):
            s.observe(self.image(491-5*i,220),i/40)
            plans.append(s.act(self.keys,i/40))
        self.assertTrue(any("a" in p or "d" in p for p in plans))
        self.assertTrue(all("f" not in p for p in plans))

    def test_immediate_overlap_only_uses_the_separation_command(self):
        s=VisualServo(self.size,self.setup,self.keys)
        found=False
        for i in range(23):
            s.observe(self.image(315,55+6*i),i/40)
            keys=s.act(self.keys,i/40)
            if s.alert:
                self.assertIn("r",keys)
                self.assertNotIn("f",keys)
                found=True
        self.assertTrue(found)

    def test_key_constraints(self):
        for update in (dict(axis="vertical"),dict(clearance="d"),dict(clearance="x"),dict(approach="g")):
            with self.assertRaises(ValueError):
                VisualServo(self.size,{**self.setup,**update},self.keys+("g",))


if __name__=="__main__":unittest.main()
