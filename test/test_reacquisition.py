"""Neutral pointer re-identification after ambiguous partial observations."""
from pathlib import Path
import sys
import unittest

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.steering import VisualServo


class ReacquisitionTests(unittest.TestCase):
    size=(480,300)
    name="#edcb66"
    tint="#f6b483"

    def observer(self):
        return VisualServo(self.size,dict(axis="angle",origin=[250,500],
            negative="i",positive="o"),("i","o","e"))

    def sample(self,s,i,marks):
        image=Image.new("RGBA",self.size,"#11192a")
        draw=ImageDraw.Draw(image)
        for x,y,color in marks:
            draw.polygon([(x+20,y),(x-11,y-10),(x-6,y),(x-11,y+10)],fill=color)
        s.observe(bytearray(image.tobytes("raw","BGRA")),i/40)
        out=s.act(("i","o","e"),i/40)
        if s.current is None:
            self.assertFalse(out)
            return None
        return round(s.current.x)

    def test_colored_echo_then_return_before_echo_vanishes(self):
        s=self.observer()
        samples=[]
        for i in range(42):
            marks=[]
            if i<9:marks.append((120,150,self.name))
            if 9<=i<24:marks.append((370,40,self.tint))
            if i>=13:marks.append((240,200,self.name))
            samples.append(self.sample(s,i,marks))
        self.assertTrue(all(v is None for v in samples[9:13]),samples)
        self.assertTrue(all(v and abs(v-240)<7 for v in samples[14:]),samples)

    def test_two_indistinguishable_new_markers_require_more_evidence(self):
        s=self.observer()
        for i in range(10):
            self.sample(s,i,[(120,150,self.name)])
        for i in range(10,22):
            found=self.sample(s,i,[(350,70,self.name),(350,230,self.name)])
            self.assertIsNone(found,"No evidence distinguishes these two candidates.")

    def test_preexisting_exact_copy_stays_disqualified_during_loss(self):
        s=self.observer()
        history=[]
        for i in range(72):
            marks=[(350,70,self.name)]
            if i<12 or i>=62:marks.append((120,150,self.name))
            history.append(self.sample(s,i,marks))
        self.assertTrue(all(x is None for x in history[12:62]))
        self.assertTrue(all(x and abs(x-120)<7 for x in history[62:]))


if __name__=="__main__":unittest.main()
