"""The cursor must never invent motion, leak a position or react to physical input."""
from pathlib import Path
import os
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.pointer import HOLD,FADE,Pointer,render
from skydive_pipeline.brand import status_origin


@patch.dict(os.environ,SKYUSE_CURSOR="1")
class PointerTests(unittest.TestCase):
    def test_badge_avoids_pointer_at_top_center_in_physical_pixels(self):
        for w,h,left,top,dpi in ((3840,2160,-3840,0,144),(3840,2400,0,-2400,240),
                                 (1280,720,0,0,192),(1920,1080,3840,0,480)):
            screen=left,top,w,h
            size=tuple(round(v*dpi/96) for v in (250,50))
            center=left+(w-size[0])//2,top
            self.assertEqual(status_origin(screen,size),center)
            sprite=render(dpi,"move",-1,0)
            for dx in (-size[0]//2,0,size[0]//2):
                x,y=left+w//2+dx-sprite.width//2,top+1-sprite.height//2
                a,b=status_origin(screen,size,(x,y,sprite))
                self.assertTrue(left<=a and a+size[0]<=left+w and top<=b and b+size[1]<=top+h)
                self.assertTrue(a>=x+sprite.width or a+size[0]<=x or b>=y+sprite.height)
                self.assertEqual(status_origin(screen,size,(x,top+h//2,sprite)),center)

    def test_hotspot_and_fade(self):
        for dpi in (96,120,144,168,192,240,288,384,480):
            mark=Pointer()
            point=(-121,138)
            mark.show("click",point,0)
            x,y,bg=mark.frame(point,True,dpi,.01)
            self.assertEqual(bg.mode,"RGBA")
            self.assertEqual((x+bg.width//2,y+bg.height//2),point)
            self.assertGreater(bg.getpixel((bg.width//2,bg.height//2))[-1],40)
            self.assertLess(mark.frame(point,True,dpi,HOLD+FADE*.92)[2].getchannel("A").getextrema()[1],50)
            self.assertIsNone(mark.frame(point,True,dpi,HOLD+FADE))
            self.assertIsNone(mark.last)

    def test_manual_takeover_lost_focus_and_stale_clear(self):
        wake=threading.Event()
        mark=Pointer(wake=wake)
        p=(55,92)
        mark.show("move",p,0)
        self.assertTrue(wake.is_set())
        old=mark.last
        mark.show("right",p,0)
        mark.clear(old)
        self.assertEqual(mark.last.kind,"right")
        self.assertIsNone(mark.frame((55,93),True,96,.1))
        self.assertIsNone(mark.frame(p,True,96,.11))
        mark.show("wheel",p,0)
        self.assertIsNone(mark.frame(p,False,96,.05))
        self.assertIsNone(mark.last)

    def test_drag_and_pulses(self):
        mark=Pointer()
        for kind,expected in (("down","down"),("move","held"),("up","up"),("move","move")):
            mark.show(kind,[1,3],0)
            self.assertEqual(mark.last.kind,expected)
        marks={render(144,kind,6,0).tobytes() for kind in ("click","right","double")}
        self.assertEqual(len(marks),3)
        self.assertIs(render(96,"move",-1,0),render(96,"move",-1,0))

    def test_disabled_invalid_inputs_and_idle_never_render(self):
        with patch.dict(os.environ,SKYUSE_CURSOR="0"):
            disabled=Pointer()
        for mark in (disabled,Pointer(False)):
            mark.show("click",[2,3])
            self.assertIsNone(mark.last)
        mark=Pointer()
        for name,value in (("key",[1,2]),("move",[1,True]),("move",[1,2,3]),("type",None)):
            mark.show(name,value)
        self.assertIsNone(mark.frame((1,2),True,96))

if __name__=="__main__":unittest.main()
