"""Neutral layout equivalence across the optional native scanner and Pillow."""
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import Mock,patch

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import clef_layout as layout, clef_pixels as pixels


def outcome(fn,mask):
    try:
        return fn(mask)
    except ValueError as exc:
        if str(exc).startswith("Fensterstruktur"):
            return -2
        if str(exc).startswith("Zu viele"):
            return -3
        raise


def marks(cols,rows,gap_x=6,gap_y=4,border=2):
    dx,dy=12+gap_x,10+gap_y
    mask=Image.new("L",(cols*dx+2*border-gap_x,rows*dy+2*border-gap_y))
    for i in range(cols*rows):
        x,y=border+(i%cols)*dx,border+(i//cols)*dy
        mask.paste(255,(x,y,x+12,y+10))
    return mask


def fixtures(random_count=80):
    for w in (1,2,7,8,9,15,16,17,31,32,63,64,127,721,1280):
        for v in (0,1,255):
            yield Image.new("L",(w,33),v)
    for dx in (0,1,4,5,6,7,14):
        for dy in (0,1,3,4,5,9):
            for border in (1,2,8):
                yield marks(3,3,dx,dy,border)
    yield marks(9,9)
    yield marks(10,9)
    yield Image.new("L",(1280,900),255)
    rnd=random.Random(632581)
    for i in range(random_count):
        w,h=rnd.randint(21,521),rnd.randint(21,331)
        mask=Image.new("L",(w,h))
        pen=ImageDraw.Draw(mask)
        for _ in range(rnd.randint(1,42)):
            x,y=rnd.randrange(w),rnd.randrange(h)
            box=(x,y,min(w-1,x+rnd.randrange(45)),min(h-1,y+rnd.randrange(33)))
            val=rnd.choice((1,23,254,255,255,255,255))
            if i%3==0:
                pen.rectangle(box,outline=val)
            elif i%3==1:
                pen.ellipse(box,fill=val)
            else:
                pen.line(box,fill=val,width=rnd.randint(1,4))
        yield mask


class LayoutBoxes(unittest.TestCase):
    def test_runs_match_inclusive_gutter_rule(self):
        for n in range(256):
            row=[(n>>i)&1 for i in range(8)]
            for gap in (0,1,2,3,5,7,10):
                occupied=[i for i,v in enumerate(row) if v]
                spans=[]
                for x in occupied:
                    if not spans or x-spans[-1][1]>gap:
                        spans.append([x,x+1])
                    else:
                        spans[-1][1]=x+1
                self.assertEqual(pixels._runs(row,gap),spans)

    def test_order_and_limits(self):
        self.assertEqual(layout._portable_boxes(marks(2,2)),[
            (2,2,14,12),(20,2,32,12),(2,16,14,26),(20,16,32,26)])
        self.assertEqual(layout._portable_boxes(marks(2,2,border=1)),[])
        self.assertEqual(len(layout._portable_boxes(marks(9,9))),81)
        self.assertEqual(outcome(layout._portable_boxes,marks(10,9)),-3)
        self.assertEqual(outcome(layout._portable_boxes,Image.new("L",(1280,900),255)),-2)

    def test_missing_library_uses_reference_but_bad_results_are_rejected(self):
        im=Image.new("RGB",(48,48))
        mask=Image.new("L",im.size)
        mask.paste(255,(8,8,22,22))
        with patch.object(layout.image_compute,"layout_scanner",return_value=None):
            self.assertEqual(layout.detect(im,mask=mask),[(8,8,22,22)])
        for response in (-3,-2,-1,1,82):
            fake=Mock(return_value=response)
            with self.subTest(response=response),patch.object(
                    layout.image_compute,"layout_scanner",return_value=fake),self.assertRaises(ValueError):
                layout.detect(im,mask=mask)

    def test_native_agrees_on_empty_dense_sliced_and_nonbinary_masks(self):
        scan=layout.image_compute.layout_scanner()
        if scan is None:
            self.skipTest("optional native layout scanner unavailable")
        for idx,mask in enumerate(fixtures()):
            with self.subTest(mask=idx,size=mask.size):
                self.assertEqual(outcome(layout._portable_boxes,mask),
                                 outcome(lambda m:layout._native_boxes(m,scan),mask))
