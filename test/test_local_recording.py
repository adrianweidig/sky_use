"""Local rolling media. No IO, capture, peer or device."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from test_encoded_video import Dummy
from skydive_pipeline.encoded_video import EncodedStream, VideoOptions
from skydive_pipeline.media_audio import AudioBlock


class RollingTests(unittest.TestCase):
    def setUp(self):
        self.dll=Dummy()
        self.s=EncodedStream(self.dll,7,(8,8,340,260),(320,240),VideoOptions(fps=10))
        self.addCleanup(self.s.close)

    def push(self,i,**extras):
        self.dll.queue.append((i+1,i*1_000_000,extras))
        return self.s.next()

    def test_explicit_and_detached(self):
        self.push(0)
        self.assertIsNone(self.s._recording)
        with self.s.record(seconds=2) as rec:
            with self.assertRaises(RuntimeError):
                self.s.record()
            with self.assertRaises(ValueError):
                rec.tail()
            self.assertTrue(self.push(1).keyframe)
            self.push(2)
            self.assertEqual(len(rec.tail().frames),2)
            with self.assertRaisesRegex(ValueError,"invalid_audio"):
                rec.add_audio(AudioBlock(0,48000,bytes(1920)))
            self.assertNotIn("fixture",repr(rec.tail()))
        self.assertEqual(rec.retained,0)
        self.assertFalse(rec.frames)
        self.assertIsNone(self.s._recording)
        self.push(3)
        with self.assertRaisesRegex(ValueError,"recording_closed"):
            rec.tail()

    def test_rotation_and_monotonic_audio(self):
        with self.s.record(seconds=3,rotate=1,audio_rate=22050) as rec:
            for i in range(21):
                self.push(i)
                for k in range(5):
                    block=AudioBlock((i*5+k)*441,22050,bytes([i,k])*441)
                    rec.add_audio(block)
                with self.assertRaisesRegex(ValueError,"invalid_audio"):
                    rec.add_audio(block)
                if i in (10,20):
                    part=rec.take_part()
                    self.assertIsNone(rec.take_part())
                    self.assertTrue(part.frames[0].keyframe)
                    self.assertEqual([x.frame for x in part.frames],list(range(i-9,i+1)))
                    self.assertEqual(sum(len(x.data) for x in part.audio),44100)
                    self.assertEqual(part.audio[0].sample,(i-10)*2205)
            self.assertEqual(rec.dropped,0)
            self.assertEqual(len(rec.tail().frames),21)

    def test_trim_starts_on_keyframe_and_releases_old_audio(self):
        with self.s.record(seconds=1,audio_rate=8000) as rec:
            for i in range(38):
                self.push(i)
                rec.add_audio(AudioBlock(800*i,8000,bytes(320)))
            clip=rec.tail()
            self.assertTrue(clip.frames[0].keyframe)
            self.assertGreaterEqual(clip.frames[0].pts_100ns,27_000_000)
            self.assertTrue(all(b.sample*10_000_000>=clip.frames[0].pts_100ns*8000 for b in clip.audio))
            self.assertEqual(rec.retained,sum(len(v.data) for v in (*clip.frames,*clip.audio)))
            self.assertLessEqual(len(rec.frames),11)

    def test_split_audio_at_subframe_boundary(self):
        with self.s.record(seconds=2,audio_rate=48000) as rec:
            self.push(0)
            src=AudioBlock(0,48000,bytes(range(240))*8)
            rec.add_audio(src)
            a=rec._select(0,75_000).audio[0]
            self.assertEqual(len(a.data),720)
            self.dll.queue.append((2,75_000,{"key":1}))
            self.s.next()
            b=rec._select(75_000,200_000).audio[0]
            self.assertEqual(b.sample,360)
            self.assertEqual(a.data+b.data,src.data)

    def test_limits_and_overflow_reacquire_keyframe(self):
        for config in (dict(seconds=0),dict(seconds=True),dict(rotate=15),dict(max_bytes=970),
                       dict(audio_rate=12345)):
            with self.assertRaises(ValueError):
                self.s.record(**config)
        with self.s.record(seconds=2,max_bytes=65536) as rec:
            video=self.push(0)
            rec._append(replace(video,frame=2,pts_100ns=300_000,data=bytes(65537)))
            self.assertFalse(rec.frames)
            self.assertEqual(rec.retained,0)
            self.assertEqual(rec.dropped,1)
            self.assertTrue(self.s.refresh)
            self.assertTrue(self.push(2).keyframe)
            with self.assertRaisesRegex(ValueError,"missing_parameters"):
                rec.tail().matroska()

    def test_no_remaining_capture_after_frame_regression(self):
        with self.s.record(seconds=2) as rec:
            self.push(0)
            with self.assertRaisesRegex(RuntimeError,"source_changed"):
                self.push(0)
            self.assertTrue(rec.closed)
            self.assertFalse(rec.frames)
            self.assertTrue(self.s.closed)


if __name__=="__main__":
    unittest.main()
