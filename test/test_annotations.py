"""Rendering and state transitions for local-only annotation layers."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.annotations import Canvases, SHAPES


def pt(x,y):
    return dict(x=x,y=y)


def box(x,y,w,h):
    return dict(origin=pt(x,y),size=dict(width=w,height=h))


def scene():
    return [
        dict(type="box",**box(10,12,105,66)),
        dict(type="fill",style=dict(fill="#4381BC"),**box(125,12,105,66)),
        dict(type="rect",style=dict(width=2,stroke="#690394"),**box(242,12,105,66)),
        {"type":"line","from":pt(12,130),"to":pt(104,95)},
        dict(type="circle",center=pt(176,117),radius=29),
        dict(type="arc",center=pt(297,117),radius=29,start=25,end=290),
        dict(type="polyline",points=[pt(10,213),pt(54,162),pt(85,199),pt(105,188)]),
        dict(type="label",at=pt(125,174),text="A  7".replace("  "," ")),
        dict(type="platter",text="Prüfen",**box(242,169,105,45)),
        dict(type="angle",at=pt(325,152),degrees=-35)
    ]


class DrawTests(unittest.TestCase):
    def setUp(self):
        self.book=Canvases((360,230),clock=lambda:2.)
        self.draw=self.book.apply

    def ink(self,tool,gesture,**rest):
        return self.draw(dict(type="ink",tool=tool,gesture=gesture,**rest))

    def test_complete_scene_and_transparent_layer(self):
        self.assertEqual({m["type"] for m in scene()},SHAPES|{"angle"})
        for item in scene():
            self.draw(item)
        overlay=self.book.get()
        image=overlay.render()
        for x in (10,125,242):
            for y in (12,90,165):
                self.assertTrue(image.crop((x,y,x+105,y+56)).getbbox())
        self.assertEqual(image.getpixel((176,44)),(67,129,188,255))
        self.assertFalse(image.getpixel((0,229))[-1])
        layer=overlay.layer((10,20,720,460))
        self.assertEqual(layer.raster()[:2],(10,20))
        self.assertEqual(layer.image.size,(720,460))
        from skydive_pipeline.companion_overlay import outline
        self.assertEqual(outline(layer,144)[:2],(10,20))

    def test_canvas_ownership_and_replacement(self):
        a,b=scene()[:2]
        self.draw(dict(a,drawingID="p"))
        self.draw(dict(b,drawingID="p"))
        self.assertEqual(len(self.book.get().marks),1)
        self.draw(dict(type="canvas",action="open",canvasID="sketch",title="Neutral",
                       size=dict(width=512,height=256)))
        self.draw(a)
        overview=self.draw(dict(type="canvasList"))
        self.assertEqual(len(overview),2)
        self.assertNotIn("Neutral",str(overview))
        self.draw(dict(type="clearAnnotations",drawingID="p",canvasID="overlay"))
        self.assertIsNone(self.book.get("overlay").render().getbbox())
        self.assertIsNotNone(self.book.get().render().getbbox())
        self.draw(dict(type="canvas",canvasID="sketch",action="close"))
        self.assertEqual(self.book.selected,"overlay")
        self.book.clear()
        with self.assertRaises(ValueError):
            self.draw(a)

    def test_pressure_free_stroke_playback_and_eraser(self):
        self.ink("pen","down",points=[pt(20,40)],speed=100,size=7)
        self.ink("pen","hold")
        self.ink("pen","move",points=[pt(70,40)])
        self.ink("pen","lift",points=[pt(220,40)])
        self.assertLess(self.book.get().render(at=2.2).getbbox()[2],60)
        self.assertGreater(self.book.get().render(at=5.).getbbox()[2],218)
        self.ink("eraser","stroke",points=[pt(70,10),pt(70,70)],size=16)
        self.assertEqual(self.book.get().render().getpixel((70,40))[3],0)
        self.ink("text1","stroke",at=pt(20,90),text="Guide")
        self.assertTrue(self.book.get().render().crop((20,90,100,130)).getbbox())
        with self.assertRaises(ValueError):
            self.ink("pen","lift")

    def test_internal_clipboard_never_contains_background(self):
        self.ink("bg","on",color="#004488")
        self.draw(dict(type="fill",style={"fill":"#FD3F00"},**box(10,10,20,15)))
        self.ink("selection","stroke",**box(5,5,45,38))
        self.ink("selection","cut")
        self.assertEqual(self.book.get().clip.getpixel((0,0))[3],0)
        self.ink("selection","paste",at=pt(80,40))
        self.ink("selection","off")
        self.ink("bg","off")
        image=self.book.get().render()
        self.assertEqual(image.getpixel((90,50))[:3],(253,63,0))
        self.assertEqual(image.getpixel((15,15))[3],0)
        self.draw(dict(type="clearAnnotations"))
        self.assertIsNone(self.book.get().clip)
        self.assertIsNone(self.book.get().render().getbbox())

    def test_reject_malformed_or_out_of_scope_without_mutation(self):
        for command in [
            dict(type="arc",center=pt(3,3),radius=20,start=0,end=30),
            dict(type="label",at=pt(True,1),text="a"),
            dict(type="label",at=pt(1,1),text="A\u202eB"),
            dict(type="circle",center=pt(8,8),radius=-2),
            dict(type="rect",style={"width":float("nan")},**box(2,2,7,9)),
            dict(type="box",**box(0,0,500,700)),dict(type="line",url="outside"),
            dict(type="canvas",action="open",canvasID="../x",size=dict(width=1,height=1)),
            dict(type="canvasList",canvasID="overlay"),
            dict(type="ink",tool="selection",gesture="paste",at=pt(10,20)),
            dict(type="ink",tool="pen",gesture="move",points=[pt(1,1)]),
            dict(type="ink",tool="pen",gesture="stroke",points=[pt(0,1)]*2049)]:
            with self.subTest(kind=command["type"]),self.assertRaises(ValueError):
                self.draw(command)
        self.assertEqual(self.book.get().version,0)
        self.assertIsNone(self.book.get().render().getbbox())


if __name__=="__main__":
    unittest.main()
