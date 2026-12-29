"""Spatially skewed windows, narrow toolbars and empty visual selections."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parent))
from benchmark_window_flow import Fixture,layout,selection


def clustered(count,cols):
    im=Image.new("RGB",(1280,780),(22,32,49))
    drawing=ImageDraw.Draw(im)
    rects=[]
    for i in range(count):
        x,y=30+(40 if cols<10 else 15)*(i%cols),30+24*(i//cols)
        rect=(x,y,x+(22 if cols<10 else 7),y+13)
        drawing.rectangle(rect,fill=(185,213,239))
        rects.append(rect)
    return im,rects


class Uneven(unittest.TestCase):
    def setUp(self):
        self.f=Fixture(2,2,size=(360,196))
        offline=self.f.offline()
        self.addCleanup(offline.close)

    def test_entire_grid_and_toolbar_map_every_position(self):
        for count,cols,source in ((19,9,"crop"),(36,9,"crop"),(81,9,"crop"),
                                  (36,36,"crop"),(81,81,"groups"),(59,59,"groups")):
            plain,rects=clustered(count,cols)
            boxes=layout.detect(plain)
            self.assertEqual(len(boxes),count)
            for i,rect in enumerate(rects):
                with self.subTest(count=count,cols=cols,index=i):
                    im=plain.copy()
                    ImageDraw.Draw(im).rectangle(rect,fill=(21,209,127))
                    with patch.object(layout,"post",wraps=selection) as service:
                        box,notes=layout.locate(self.f.task,"green",im,boxes,lambda:None)
                    self.assertEqual(box,boxes[i])
                    self.assertEqual(notes["overview"],source)
                    self.assertEqual(notes["model_calls"],2)
                    self.assertEqual(service.call_count,2)
                    self.assertLessEqual(notes["group_size"],18)
                    if notes["group_size"]>9:
                        self.assertEqual(notes["sheets"],2)
                    if source=="groups" or count==81:
                        self.assertLessEqual(notes["group_size"],9)
                    self.assertEqual(list(service.call_args_list[0].args[2]["state"]),["target"])

    def test_empty_area_invalid_page_and_duplicate_anywhere(self):
        im,rects=clustered(59,59)
        boxes=layout.detect(im)
        def empty(*args):
            return 8,.99
        with patch.object(self.f.task,"call",side_effect=empty) as service,self.assertRaises(ValueError):
            layout.locate(self.f.task,"green",im,boxes,lambda:None)
        self.assertEqual(service.call_count,1)
        with patch.object(self.f.task,"call",side_effect=[(6,.99),(5,.99)]),self.assertRaises(ValueError):
            layout.locate(self.f.task,"green",im,boxes,lambda:None)
        for i in (0,-1):
            ImageDraw.Draw(im).rectangle(rects[i],fill=(21,209,127))
        with self.assertRaisesRegex(ValueError,"Mehrfach"):
            layout.unique(im,boxes[0],boxes,[])

    def test_cancel_between_overview_and_tile_does_not_send_second_request(self):
        im,rects=clustered(81,81)
        ImageDraw.Draw(im).rectangle(rects[-1],fill=(21,209,127))
        boxes=layout.detect(im)
        with patch.object(layout,"post",wraps=selection) as service:
            def guard():
                # selection() invokes the guard within the single first request.
                if service.call_count and getattr(guard,"observed",False):
                    raise RuntimeError("cancelled")
                if service.call_count:
                    guard.observed=True
            with self.assertRaisesRegex(RuntimeError,"cancelled"):
                layout.locate(self.f.task,"green",im,boxes,guard)
        self.assertEqual(service.call_count,1)
