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

    def test_solid_button_needs_four_stable_edges_inside_crop(self):
        def rectangle(color="#05b69b",left=100):
            image=Image.new("RGB",(500,320),"white")
            ImageDraw.Draw(image).rectangle([left,60,395,260],fill=color)
            output=io.BytesIO()
            image.save(output,format="JPEG",quality=92)
            return output.getvalue()
        def setup(image):
            info=self.items.preview(self.state,[15,10,1000,640],image)
            step=dict(self.step,anchor=info["anchor"],point=[250,160])
            return self.items.reference(self.state,step),step
        image=rectangle()
        view,step=setup(image)
        self.assertEqual(view.verify(image,step),((516,331),None))
        self.assertGreater(view.compare_radius,280)
        with self.assertRaises(ChangedTarget):
            view.verify(rectangle(left=107),step)
        for image in (rectangle("white"),rectangle("#999999"),rectangle(left=0)):
            view,step=setup(image)
            with self.assertRaises(ValueError):
                view.verify(image,step)

    def test_off_center_point_needs_a_closed_rectangle(self):
        def surface(change=None):
            image=Image.new("RGB",(722,385),"#f8fafc")
            draw=ImageDraw.Draw(image)
            draw.rectangle([429,149,693,358],fill="#05b69b")
            if change=="open":
                draw.rectangle([492,338,515,384],fill="#05b69b")
            if change=="obstructed":
                draw.rectangle([481,164,535,189],fill="white")
            if change=="moved":
                draw.rectangle([429,149,437,358],fill="#f8fafc")
            output=io.BytesIO()
            image.save(output,format="JPEG",quality=88)
            return output.getvalue()
        def setup(image):
            info=self.items.preview(self.state,[28,61,722,385],image)
            step=dict(self.step,anchor=info["anchor"],point=[645,254])
            return self.items.reference(self.state,step),step
        image=surface()
        view,step=setup(image)
        self.assertEqual(view.verify(image,step),((673,315),None))
        self.assertGreater(view.compare_radius,218)
        with self.assertRaises(ChangedTarget):
            view.verify(surface("moved"),step)
        for image in (surface("open"),surface("obstructed")):
            view,step=setup(image)
            with self.assertRaises(ValueError):
                view.verify(image,step)

    def test_outlined_blank_field_requires_a_complete_visible_border(self):
        def image(kind="normal"):
            sheet=Image.new("RGB",(722,385),"#f8fafc")
            draw=ImageDraw.Draw(sheet)
            edge="#949494" if kind=="plain" else "#078a7c"
            draw.rectangle([124,163,603,257],fill="white",outline=edge,width=3)
            if kind=="gap":
                draw.rectangle([256,161,271,173],fill="white")
            if kind=="overlap":
                draw.rectangle([212,180,285,230],fill="gray")
            if kind=="new":
                draw.rectangle([124,163,603,257],outline="#3250ab",width=3)
            b=io.BytesIO()
            sheet.save(b, format="JPEG", quality=84)
            return b.getvalue()
        def setup(jpeg):
            anchor=self.items.preview(self.state,[0,0,722,385],jpeg)["anchor"]
            return dict(self.step,anchor=anchor,point=[363,217])
        before=image()
        step=setup(before)
        view=self.items.reference(self.state,step)
        self.assertEqual(view.verify(before,step),((363,217),None))
        self.assertGreater(view.compare_radius,241)
        with self.assertRaises(ChangedTarget):
            view.verify(image("new"),step)
        for kind in ("plain","gap","overlap"):
            data=image(kind)
            step=setup(data)
            with self.assertRaises(ValueError):
                self.items.reference(self.state,step).verify(data,step)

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
