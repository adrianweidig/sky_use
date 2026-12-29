"""Generated, process-local drawings only. No documents, clipboard or desktop."""
from pathlib import Path
import json
import struct
import sys
import unittest

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from test_annotations import pt,box,scene
from skydive_pipeline.annotations import Canvases
from skydive_pipeline import canvas_archive as archive


def encode(obj,payload=b""):
    raw=json.dumps(obj).encode() if type(obj) is not bytes else obj
    return archive._MAGIC+struct.pack("<I",len(raw))+raw+payload


class CanvasDocuments(unittest.TestCase):
    def setUp(self):
        self.book=Canvases((360,230))
        self.book.apply(dict(type="canvas",action="open",canvasID="sketch",title="Entwurf",
                             size=dict(width=360,height=230)))
        self.draw=self.book.apply

    def ink(self,tool,gesture,**rest):
        self.draw(dict(type="ink",tool=tool,gesture=gesture,**rest))

    def test_roundtrip_every_shape_and_cutout_and_resume_editing(self):
        for index,mark in enumerate(scene()):
            self.draw(dict(mark,drawingID="v"+str(index)))
        self.ink("bg","on",color="#132B4BF0")
        self.ink("pen4","stroke",color="#77E2FB",points=[pt(27,11),pt(178,95),pt(330,40)],
                 speed=10,size=4.5,drawingID="path")
        self.ink("eraser","stroke",points=[pt(90,25),pt(45,180)])
        self.ink("selection","stroke",**box(120,12,105,66))
        self.ink("selection","cut")
        self.ink("selection","paste",at=pt(200,114))
        before=self.book.get()
        data=self.book.archive("sketch")
        result=self.book.restore(data,as_name="copy")
        self.assertEqual(result,dict(canvasID="copy",version=1))
        after=self.book.get()
        self.assertEqual((after.title,after.background,after.size),("Entwurf","#132B4BF0",(360,230)))
        self.assertIsNone(after.clip)
        self.assertIsNone(after.selection)
        self.assertIsNone(after.pending)
        for scale in (1,2,3):
            self.assertEqual(before.render(selection=False,scale=scale).tobytes(),
                             after.render(scale=scale).tobytes())
        self.draw(dict(type="clearAnnotations",drawingID="v1"))
        self.assertEqual(len(after.marks)+1,len(before.marks))
        self.draw(dict(type="canvas",canvasID="sketch",action="close"))
        self.book.restore(data)
        self.assertEqual(self.book.archive("sketch"),data)

    def test_no_live_layer_private_clipboard_or_incomplete_stroke(self):
        with self.assertRaises(ValueError):
            self.book.archive("overlay")
        self.ink("pen","down",points=[pt(10,8)])
        with self.assertRaises(ValueError):
            self.book.archive("sketch")
        self.ink("pen","lift")
        data=self.book.archive("sketch")
        for name in (None,"overlay","bad/path"):
            with self.assertRaises(ValueError):
                self.book.restore(data,as_name=name)
        self.assertEqual(len(self.book.items),2)
        self.assertEqual(self.book.selected,"sketch")
        self.book.clear()
        with self.assertRaises(ValueError):
            self.book.restore(data)

    def test_untrusted_fields_commands_and_rasters_cannot_change_existing_page(self):
        doc,unused=archive._contents(self.book.archive("sketch"))
        self.assertFalse(unused)
        sample=dict(scene()[0],drawingID="same")
        invalid=[
            b"SKYINK",b"",bytearray(b"content"),encode(dict(doc,file="file")),
            encode(b'{"marks":[],"marks":[]}'),encode(b"[[["*450+b"]]]"*450),
            encode(dict(doc,marks=[dict(type="click",x=13,y=5)])),
            encode(dict(doc,marks=[dict(type="canvas",action="close",canvasID="sketch")])),
            encode(dict(doc,marks=[dict(sample,canvasID="overlay")])),
            encode(dict(doc,marks=[dict(type="label",at=pt(0,0),text="\u202Eexample")])),
            encode(dict(doc,marks=[dict(type="arc")])),
            encode(dict(doc,marks=[dict(sample,style=dict(width=float("nan")))])),
            encode(dict(doc,marks=[sample,sample])),
            encode(dict(doc,marks=[sample]*257)),
            encode(dict(doc,marks=[dict(type="bitmap",at=pt(2,2),size=dict(width=4,height=4))]),b"tiny"),
            encode(dict(doc,marks=[dict(type="bitmap",at=pt(359,2),size=dict(width=4,height=4))]),bytes(64)),
            encode(doc,b"extra"),encode(dict(doc,canvasID="overlay")),
            encode(dict(doc,marks=[dict(type="ink",tool="selection",gesture="paste",at=pt(0,0))])),
        ]
        for n,bad in enumerate(invalid):
            with self.subTest(case=n),self.assertRaises(ValueError):
                self.book.restore(bad,as_name="new")
            self.assertEqual(list(self.book.items),["overlay","sketch"])
            self.assertEqual(self.book.selected,"sketch")

    def test_budget_and_explicit_owner_only(self):
        data=self.book.archive("sketch")
        for i in range(7):
            self.book.restore(data,as_name="note"+str(i))
        with self.assertRaises(ValueError):
            self.book.restore(data,as_name="over")
        with self.assertRaises(ValueError):
            self.book.apply(dict(type="canvas",action="restore",canvasID="remote",data=data))
        self.assertEqual(len(self.book.items),9)


if __name__=="__main__":
    unittest.main()
