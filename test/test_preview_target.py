"""Image selections are local, bounded and bound to the reviewed crop."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.anchors import Anchors
from skydive_pipeline.preview_target import ChangedTarget, validate_point
from portable_input import validate


def picture(move=0,other=0):
    im=Image.new("RGB",(256,128),"white")
    d=ImageDraw.Draw(im)
    d.ellipse((26+move,29,60+move,64),fill="black")
    d.rectangle((197+other,38,227+other,78),fill="#ab14bb")
    buf=io.BytesIO()
    im.save(buf,format="JPEG")
    return buf.getvalue()


class Tests(unittest.TestCase):
    def setUp(self):
        self.items=Anchors()
        self.state=dict(window="10.1",generation=2,bounds=[-100,10,1800,1024],foreground=True)
        self.region=[12,10,512,256]
        info=self.items.preview(self.state,self.region,picture())
        self.step=dict(action="click",target="Round symbol",point=[40,42],anchor=info["anchor"],via="preview")
        self.view=self.items.reference(self.state,self.step)

    def test_fast_grid_equals_individual_tile_checks_including_partial_edges(self):
        for size in ((8,8),(17,15),(35,91),(256,128),(1024,577)):
            image=Image.new("RGB",size,"#413a58")
            ImageDraw.Draw(image).line((0,0,size[0]-1,size[1]-1),fill="yellow",width=4)
            cells=self.view.index(image)
            reference={(x,y):self.view.digest(image,x,y)
                       for y in range(0,image.height,16) for x in range(0,image.width,16)}
            self.assertEqual(cells,reference)

    def test_scaling_round_trip_and_changed_target(self):
        self.assertEqual(self.view.verify(picture(other=1),self.step),((93,95),None))
        with self.assertRaises(ValueError):self.view.verify(picture(move=2),self.step)
        with self.assertRaises(ValueError):self.view.verify(picture(),dict(self.step,point=[120,92]))
        self.assertNotIn(picture(),vars(self.view).values())

    def test_both_ends_of_drag_are_checked(self):
        step=dict(self.step,action="drag",to=[208,52])
        validate(step)
        self.assertEqual(self.view.verify(picture(),step),((93,95),(429,115)))
        with self.assertRaises(ValueError):self.view.verify(picture(other=2),step)

    def test_change_suggests_only_a_subregion_without_issuing_a_new_anchor(self):
        for action,end in (("click",None),("drag",[208,52])):
            step=dict(self.step,action=action,**({"to":end} if end else {}))
            with self.assertRaises(ChangedTarget) as fail:
                self.view.verify(picture(move=2),step)
            details=fail.exception.details
            self.assertEqual(details["code"],"preview_changed")
            self.assertNotIn("anchor",details)
            x,y,w,h=details["suggested_region"]
            self.assertTrue(12<=x<=93<x+w<=524 and 10<=y<=95<y+h<=266)
            if end:self.assertTrue(x<=429<x+w and y<=115<y+h)
            self.assertIs(self.items.last_preview,self.view)
        edge=ChangedTarget((31,95,85,80),[(31,95)])
        self.assertEqual(edge.details["suggested_region"],[31,95,49,49])
        self.assertNotIn("suggested_region",ChangedTarget((3,4,36,36),[(16,16)]).details)

    def test_bounds_and_types(self):
        for p in ([256,55],[1,128],[True,42],[-1,0],[1],[2,2,2]):
            with self.assertRaises(ValueError):self.view.verify(picture(),dict(self.step,point=p))
        for change in (dict(anchor=""),dict(via="ocr"),dict(via="auto"),dict(region=[0,0,9,9]),dict(point=[True,42])):
            with self.assertRaises(ValueError):validate_point(dict(self.step,**change))

    def test_changed_window_expiry_and_replacement(self):
        for change in (dict(generation=3),dict(window="12.2"),dict(foreground=False),dict(bounds=[1,1,1,1])):
            with self.assertRaises(ValueError):self.items.restrict(dict(self.state,**change),self.step)
        with patch("skydive_pipeline.preview_target.clock",return_value=self.view.expires):
            with self.assertRaises(ValueError):self.items.reference(self.state,self.step)
        self.items.preview(self.state,self.region,picture())
        with self.assertRaises(ValueError):self.items.reference(self.state,self.step)

if __name__=="__main__":unittest.main()
