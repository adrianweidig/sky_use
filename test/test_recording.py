"""Verify the shipped player against its recording evidence, without network or codecs."""
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import struct
import unittest

ROOT=Path(__file__).resolve().parents[1]
MEDIA=ROOT/"docs"/"media"


class Player(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags=[]

    def handle_starttag(self,tag,attrs):
        self.tags.append((tag,dict(attrs)))


class Recording(unittest.TestCase):
    def test_player_points_to_one_unchanged_local_video_and_all_chapters(self):
        delivery=json.loads((ROOT/"paper"/"data"/"recording.json").read_text("utf-8"))["delivery"]
        player=Player()
        player.feed((MEDIA/"index.html").read_text("utf-8"))
        sources=[a["src"] for tag,a in player.tags if tag=="source"]
        self.assertEqual(sources,["skyuse-demo.mp4"])
        videos=[a for tag,a in player.tags if tag=="video"]
        self.assertEqual(len(videos),1)
        self.assertIn("playsinline",videos[0])
        self.assertEqual(videos[0]["poster"],"skyuse-poster.jpg")
        self.assertTrue((MEDIA/videos[0]["poster"]).is_file())
        self.assertFalse(any("://" in v or v.startswith("//") for _,a in player.tags
                             for k,v in a.items() if k in ("src","href","poster")))
        times=[float(a["href"].split("#t=")[1]) for tag,a in player.tags
               if tag=="a" and a.get("href","").startswith(sources[0]+"#t=")]
        self.assertEqual(times,[ch["output_time_s"] for ch in delivery["chapters"] if ch["label"]])
        self.assertEqual(len(times),10)
        file=MEDIA/sources[0]
        self.assertEqual(file.stat().st_size,delivery["files"]["compact"]["bytes"])
        self.assertLess(file.stat().st_size,10_000_000)
        video=file.read_bytes()
        self.assertEqual(hashlib.sha256(video).hexdigest(),delivery["files"]["compact"]["sha256"])
        # MP4 top-level box order, indexed start and exact duration in movie ticks.
        boxes=[]
        pos=0
        while pos<len(video):
            length,kind=struct.unpack_from(">I4s",video,pos)
            self.assertGreaterEqual(length,8)
            self.assertLessEqual(pos+length,len(video))
            if kind==b"moov":
                self.assertEqual(video[pos+12:pos+16],b"mvhd")
                self.assertEqual(video[pos+16],0)
                units,ticks=struct.unpack_from(">II",video,pos+28)
                self.assertGreater(units,0)
                self.assertEqual(ticks*delivery["fps"],delivery["output_frames"]*units)
                self.assertLessEqual(ticks,120*units)
            boxes.append(kind)
            pos+=length
        self.assertLess(boxes.index(b"moov"),boxes.index(b"mdat"))


if __name__=="__main__":unittest.main()
