"""Exercise the actual demo graphics without desktop, model or mouse access."""
import math
import os
from pathlib import Path
import sys
import unittest
from PIL import Image,ImageColor

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.showcase import geometry, size_for, GOLD, GREEN, disc, panel


class Showcase(unittest.TestCase):
    def test_scales_and_safe_target_extents(self):
        for size in ((640,360),(1366,768),(1920,1080),(2560,1440),(3840,2160),(3840,2400),(1080,1920),(7680,4320)):
            w,h=size_for(*size)
            with self.subTest(size=size):
                self.assertTrue(w<=size[0] and h<=size[1] and 9*w==16*h)
                layout=geometry(w)
                for roi,key,color in (("first","green",GREEN),("second","gold",GOLD)):
                    x,y,rw,rh=layout[roi]
                    self.assertTrue(0<x<x+rw<=w and 0<y<y+rh<=h)
                    cx,cy=layout[key]
                    tile=disc(layout["disc"],color)
                    r=tile.width//2
                    self.assertEqual(tile.getpixel((r,r))[:3],ImageColor.getrgb(color))
                    for phase in range(24):
                        target=round(w*(2000-720*math.cos(phase*math.pi/12))/3840) if key=="green" else cx
                        self.assertTrue(x<=target-r and x+rw>=target+r and y<=cy-r and y+rh>=cy+r)
        with self.assertRaises(ValueError):size_for(320,180)

    @unittest.skipUnless("WINDIR" in os.environ,"Windows typography")
    def test_windows_demo_art_is_drawn_at_output_resolution(self):
        for w in (1280,1920,3840):
            size=size_for(w,w)
            art=panel(size,Path(os.environ["WINDIR"])/"Fonts")
            self.assertEqual(art.size,size)
            self.assertEqual(art.mode,"RGB")
            layout=geometry(w)
            for name in ("first","second"):
                x,y,width,height=layout[name]
                patch=art.crop((x,y,x+width,y+height))
                # Both lanes are empty before the real targets are drawn.
                self.assertLess(patch.getextrema()[0][1],170)
                self.assertLess(patch.getextrema()[1][1],170)


if __name__=="__main__":unittest.main()
