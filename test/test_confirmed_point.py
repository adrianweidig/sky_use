"""Two matching observations can suggest a point, never dispatch or expand a crop."""
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import sys
import unittest

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_local_interop import Host


class Correspondence(unittest.TestCase):
    def setUp(self):
        h=self.host=Host()
        self.image=Image.new("RGB",(360,230),"#FFFFFF")
        pen=ImageDraw.Draw(self.image)
        pen.rectangle((26,42,41,57),outline="#000000",width=2)
        pen.text((49,42),"Option",fill="black")
        h.jpeg=self.encode(self.image)
        self.control=h.control()
        self.addCleanup(self.control.close)
        self.peer=dict(label="Option",role="check",box=[48,48,212,40])
        self.line=dict(label="D Option",role="text",box=[26,41,78,19])

    @staticmethod
    def encode(image):
        buf=BytesIO()
        image.save(buf,format="JPEG",quality=95)
        return buf.getvalue()

    def locate(self,*,peers=None,lines=None,frame=None,picture=None,partial=False):
        picture=picture or self.host.picture
        return self.control.control_point("Option",picture=picture,
            accessible=dict(targets=[self.peer] if peers is None else peers,
                            frame=picture.frame,incomplete=partial),
            ocr=dict(targets=[self.line] if lines is None else lines,
                     frame=picture.frame if frame is None else frame))

    def test_mark_requires_role_geometry_and_one_exact_accessible_name(self):
        self.assertEqual(self.locate(),dict(x=65,y=50))
        self.assertEqual(self.host.actions,[])
        self.assertEqual(self.host.decisions,[])
        for info in (dict(role="button"),dict(label="Other"),dict(label="D Option"),
                     dict(box=[48,80,212,40]),dict(box=[15,48,212,40])):
            with self.assertRaises(ValueError):
                self.locate(peers=[dict(self.peer,**info)])
        for label in ("No Option","Nicht Option","A B Option","D Option extra","Option 2"):
            with self.assertRaises(ValueError):
                self.locate(lines=[dict(self.line,label=label)])

    def test_partial_overlapping_and_multiple_targets_are_blocked(self):
        for args in (dict(peers=[self.peer,self.peer]),dict(lines=[self.line,self.line]),
                     dict(peers=[self.peer,dict(self.peer,label="Cover")]),dict(partial=True),
                     dict(peers=[]),dict(lines=[]),dict(frame=100)):
            with self.assertRaises(ValueError):
                self.locate(**args)
        self.assertFalse(self.host.actions)

    def test_old_forged_and_missing_symbol(self):
        old=self.host.picture
        self.host.jpeg=self.encode(Image.new("RGB",self.image.size,"white"))
        with self.assertRaisesRegex(ValueError,"replaced_picture"):
            self.locate(picture=replace(old,jpeg=self.host.jpeg))
        self.host.picture=self.control.capture(after=old.frame)
        with self.assertRaisesRegex(ValueError,"stale_capture"):
            self.locate(picture=old)
        with self.assertRaisesRegex(ValueError,"unconfirmed_control"):
            self.locate()
        self.assertFalse(self.host.actions)
