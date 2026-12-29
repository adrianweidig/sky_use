"""Synthetic owned clip boundaries. No decoder process or desktop."""
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.encoded_video import VideoPacket
from skydive_pipeline.local_recording import LocalClip


def packet(index):
    buf=BytesIO()
    Image.new("RGB",(72,50),(index*50,0,0)).save(buf,format="JPEG")
    return VideoPacket(42,10+index*2,(72,50),420000+index*430000,0.,"jpeg",
                       "software",True,None,None,buf.getvalue())


class Review(unittest.TestCase):
    def setUp(self):
        self.items=tuple(map(packet,range(4)))
        self.clip=LocalClip(25,self.items,())

    def test_seek_does_not_read_audio_or_start_a_decoder_for_jpeg(self):
        with patch("skydive_pipeline.clip_review.subprocess.run") as run:
            view=self.clip.review()
            self.assertEqual(view.at(42).frame,10)
            picture=view.at(43)
            self.assertEqual((picture.frame,picture.elapsed_100ns),(12,430000))
            self.assertEqual(view.after(42,11).frame,12)
            self.assertEqual(view.after(42,12).frame,14)
            self.assertEqual(view.at(168).frame,16)
            self.assertNotIn("image",repr(picture))
            run.assert_not_called()

    def test_wrong_boundaries_are_not_silently_clamped(self):
        view=self.clip.review()
        for bad in (-1,169,True,0.5):
            with self.assertRaises(ValueError):
                view.at(bad)
        for args in ((42,9),(42,16),(42,True),(41,10)):
            with self.assertRaises(ValueError):
                view.after(*args)

    def test_mixed_or_reordered_frames(self):
        for change in (dict(generation=41),dict(frame=10),dict(pts_100ns=420000),
                       dict(codec="hevc"),dict(size=(50,72)),dict(data=b""),dict(keyframe=False)):
            broken=self.items[:1]+(replace(self.items[1],**change),)+self.items[2:]
            with self.assertRaises(ValueError):
                replace(self.clip,frames=broken).review()
        with self.assertRaisesRegex(ValueError,"invalid_picture_size"):
            replace(self.clip,frames=tuple(replace(p,size=(50,72)) for p in self.items)).review().at(0)

    def test_external_decoder_is_opt_in(self):
        frame=replace(self.items[0],codec="h264",data=b"\0\0\0\1\x65\x7f")
        view=LocalClip(24,(frame,),()).review()
        with patch("skydive_pipeline.clip_review.subprocess.run") as process:
            for exe in (None,"ffmpeg",r"\\example\test\ffmpeg.exe"):
                with self.assertRaisesRegex(ValueError,"local_decoder_required"):
                    view.at(0,ffmpeg=exe)
            process.assert_not_called()
