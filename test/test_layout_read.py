"""An existing consented feed is substituted with arrays. No device is opened."""
import ctypes as C
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import clef_layout,clef_window,graphics
from skydive_pipeline.frames import RegionStream


class Read(unittest.TestCase):
    def setUp(self):
        mode=patch.dict("os.environ",{"SKYUSE_COMPUTE":"auto"})
        mode.start()
        self.addCleanup(mode.stop)
        self.seq,self.path,self.age=7,1,1.2
        self.image=Image.new("RGB",(213,65),(180,170,230))
        ImageDraw.Draw(self.image).rectangle((27,17,45,33),fill="white")
        self.mask=graphics.reference(self.image)
        self.dll=SimpleNamespace(sky_region_scaled=Mock(return_value=4),
                                 sky_region_layout=Mock(side_effect=self.read))
        self.view=RegionStream(self.dll,9,(7,4,426,130),self.image.size)

    def read(self,gen,after,x,y,w,h,dw,dh,output,capacity,age,mask,size,path):
        self.assertEqual((gen,x,y,w,h,dw,dh),(9,7,4,426,130,213,65))
        self.assertEqual(size,213*65)
        self.assertEqual(capacity,size*4)
        age._obj.value=self.age
        path._obj.value=self.path
        C.memmove(output,self.image.tobytes("raw","BGRX"),capacity)
        C.memmove(mask,self.mask.tobytes(),size)
        return self.seq

    def test_one_frame_supplies_matching_mask_and_color(self):
        view=self.view
        shot,mask=view.next_layout()
        self.assertEqual((view.frame,view.count,view.layout_path),(7,1,"d3d11_fused"))
        self.assertEqual(self.image.tobytes(),Image.frombytes("RGB",view.size,bytes(shot),"raw","BGRX").tobytes())
        self.assertEqual(mask.tobytes(),self.mask.tobytes())
        self.assertFalse(any(view._mask))
        with patch.object(clef_layout.pixels,"edges",side_effect=AssertionError):
            self.assertEqual(len(clef_layout.detect(self.image,mask=mask)),1)
        self.path,self.seq=2,10
        view.next_layout()
        self.assertEqual((view.layout_path,view.skipped),("native_cpu",2))
        self.dll.sky_region_scaled.assert_not_called()

    def test_wrong_geometry_or_mode_is_refused(self):
        for bad in [Image.new("L",(48,48)),self.image]:
            with self.assertRaises(ValueError):
                clef_layout.detect(self.image,mask=bad)

    def test_failed_or_reused_frame_cannot_trigger_another_read(self):
        self.view.frame=3
        for seq,path,age in [(-1,1,1),(3,1,1),(2,1,1),(4,7,1),(4,2,float("nan")),(4,2,-1)]:
            self.seq,self.path,self.age=seq,path,age
            with self.assertRaises(RuntimeError):
                self.view.next_layout()
            self.assertEqual(self.view.frame,3)
            self.assertFalse(any(self.view.pixels))
            self.assertFalse(any(self.view._mask))
        self.seq=0
        self.assertIsNone(self.view.next_layout())
        self.dll.sky_region_scaled.assert_not_called()

    def test_legacy_or_native_size_or_manual_backend_uses_standard_feed(self):
        old=SimpleNamespace(sky_region_scaled=Mock(return_value=3))
        for view in (RegionStream(old,9,(0,0,50,36),(25,18)),
                     RegionStream(self.dll,9,(0,0,13,16))):
            self.assertIsNone(view.next_layout()[1])
        with patch.dict("os.environ",{"SKYUSE_COMPUTE":"cpu"}):
            self.assertIsNone(self.view.next_layout()[1])
        self.dll.sky_region_layout.assert_not_called()

    def test_window_search_and_review_use_distinct_samples(self):
        flow=object.__new__(clef_window.WindowFlow)
        flow.view=self.view
        image,seq,stamp,mask=flow.capture(3,with_layout=True)
        self.assertEqual(seq,7)
        self.assertEqual(mask.tobytes(),graphics.reference(image).tobytes())
        self.assertEqual(len(flow.capture()),3)
        self.assertEqual(self.dll.sky_region_layout.call_count,1)
        self.assertEqual(self.dll.sky_region_scaled.call_count,1)

    def test_legacy_or_disabled_layout_validates_each_sample_before_publish(self):
        def standard(gen,after,x,y,w,h,dw,dh,output,capacity,age):
            C.memset(output,77,capacity)
            age._obj.value=self.age
            return self.seq
        read=Mock(side_effect=standard)
        view=RegionStream(SimpleNamespace(sky_region_scaled=read),5,(0,0,20,20))
        value=view.next()
        self.assertEqual(value[0],77)
        for self.seq,self.age in ((7,0),(6,0),(-1,0),(9,float("nan")),(9,-1),(9,float("inf"))):
            with self.subTest(frame=self.seq,age=self.age),self.assertRaises(RuntimeError):
                view.next_layout()
            self.assertFalse(any(value))
            self.assertEqual((view.frame,view.count,view.skipped),(7,1,0))
        self.seq,self.age=0,0
        self.assertIsNone(view.next())
        self.seq=10
        self.assertIs(value,view.next())
        self.assertEqual((view.frame,view.count,view.skipped),(10,2,2))
        read.side_effect=OSError("lost")
        with self.assertRaises(OSError):
            view.next()
        self.assertFalse(any(value))

    def test_no_unsigned_wrap_before_native_read(self):
        for value in (True,-1,2**32,7.5):
            with self.assertRaises(ValueError):
                RegionStream(self.dll,value,(0,0,13,16))
            self.view.frame=value
            for fn in (self.view.next,self.view.next_layout):
                with self.assertRaises(ValueError):
                    fn()
        with self.assertRaises(ValueError):
            RegionStream(self.dll,0,(0,0,13,16))
        self.dll.sky_region_scaled.assert_not_called()
        self.dll.sky_region_layout.assert_not_called()
