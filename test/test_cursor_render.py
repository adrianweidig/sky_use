"""Inspect generated pointer sprites without creating a surface."""
from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.pointer import Pointer, radial, render, ripple, trace


@patch.dict(os.environ, SKYUSE_CURSOR="1", SKYUSE_REDUCED_MOTION="0")
class RenderTests(unittest.TestCase):
    def test_ring_symmetry_and_idle_cache(self):
        for dpi in (96,120,168,240,480):
            ptr=Pointer()
            ptr.prepare(dpi)
            sprite=render(dpi,"move",-1,0)
            edge=sprite.width
            original=radial(edge).tobytes()
            ring=ripple(edge,"double",12)
            self.assertEqual(original,radial(edge).tobytes())
            self.assertEqual(ring.tobytes(),ring.transpose(Image.Transpose.FLIP_LEFT_RIGHT).tobytes())
            self.assertEqual(ring.tobytes(),ring.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes())
            alpha=ring.getchannel("A")
            self.assertGreater(alpha.getextrema()[1],100)
            self.assertFalse(alpha.getpixel((edge//2,edge//2)))
            self.assertIs(sprite,render(dpi,"move",-1,0))

    def test_direction_reversal_and_large_jumps_never_clip(self):
        for dpi in (96,144,240,480):
            for dx,dy in ((1,0),(0,1),(-1,-1),(1,-1)):
                pointer=Pointer()
                p=(-32,77)
                for index,jump in enumerate((430,180,4,36,0)):
                    pointer.show("move",(p[0]+jump*dx,p[1]+jump*dy),index*.008)
                x,y,image=pointer.frame(p,True,dpi,.034)
                self.assertEqual((x+image.width//2,y+image.height//2),p)
                clear=Image.new("RGBA",image.size)
                tail=trace(clear,pointer.last,.002)
                l,t,r,b=tail.getbbox()
                self.assertTrue(l>0 and t>0 and r<image.width and b<image.height)
                self.assertIs(trace(clear,pointer.last,.09),clear)
                self.assertIs(pointer.frame(p,True,dpi,.15)[2],render(dpi,"move",-1,0))

    def test_reduced_motion_and_held_feedback(self):
        with patch.dict(os.environ,SKYUSE_REDUCED_MOTION="1"):
            ptr=Pointer()
            ptr.prepare(96)
            ptr.show("move",(1,2),0)
            ptr.show("move",(20,2),.01)
            self.assertFalse(ptr.last.trail)
            ptr.show("click",(20,2),.012)
            self.assertIs(ptr.frame((20,2),True,96,.02)[2],render(96,"move",-1,0))
            ptr.show("down",(20,2),.1)
            pressed=ptr.frame((20,2),True,96,.101)[2]
            self.assertTrue(ImageChops.difference(pressed,render(96,"move",-1,0)).getbbox())
            self.assertIsNone(ptr.frame((21,2),True,96,.103))


if __name__=="__main__":
    unittest.main()
