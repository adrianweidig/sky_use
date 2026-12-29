"""Clock, DLL and receiver reports are test doubles. No data leaves this process."""
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import Mock

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from test_encoded_video import Dummy
from skydive_pipeline.encoded_video import EncodedStream
from skydive_pipeline.media_delivery import LinkSample, MediaDelivery
from skydive_pipeline.media_packets import unpack_video


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.dll=Dummy()
        self.s=EncodedStream(self.dll,7,(8,8,340,260),(320,240))
        self.now=9.
        self.d=MediaDelivery(self.s,96,clock=lambda:self.now,mtu=640)
        self.addCleanup(self.s.close)

    def test_pacing_does_not_repeat_or_catch_up(self):
        self.dll.queue.extend([(1,0,{}),(4,333333,{}),(9,833333,{})])
        first=self.d.next()
        self.assertEqual(unpack_video(first,ssrc=self.d.track.ssrc,payload_type=96),b"\0\0\0\1\x65\xab\xcd")
        self.now+=.01
        self.assertIsNone(self.d.next())
        self.now+=.023
        self.assertEqual(self.d.next().frame,4)
        self.now+=.25
        self.assertEqual(self.d.next().frame,9)
        self.assertIsNone(self.d.next())
        self.assertEqual(self.dll.sky_codec_next.call_count,3)
        info=self.d.status()
        self.assertEqual(info["frames"],3)
        self.assertEqual(info["paths"],{"d3d":3})
        self.assertEqual(info["measured_fps"],round(2/.283,2))
        self.assertEqual(info["measured_bps"],round(8*2*15/.283))
        self.assertNotIn("data",info)

    def test_hysteresis_bandwidth_and_guarded_recovery(self):
        poor=LinkSample(340,.05,.11,80,240,1_000_000)
        good=LinkSample(50,.001,.002,5,12,10_000_000)
        a=self.d.report(poor)
        self.assertFalse(a["degraded"])
        self.assertEqual(len(a["signals"]),5)
        with self.assertRaisesRegex(ValueError,"frequent"):
            self.d.report(poor)
        self.now+=1
        b=self.d.report(poor)
        self.assertEqual((b["requested_bps"],b["target_fps"]),(800_000,22))
        self.assertTrue(b["degraded"])
        self.dll.queue.append((1,0,{"bitrate":800_000}))
        self.d.next()
        self.assertEqual(self.dll.requests[0][-1],800_000)
        self.assertEqual(self.d.status()["accepted_bps"],800_000)
        for i in range(40):
            self.now+=1
            r=self.d.report(good)
            if i<4:self.assertEqual(r["requested_bps"],800_000)
        self.assertFalse(r["degraded"])
        self.assertEqual((r["requested_bps"],r["target_fps"]),(4_000_000,30))

    def test_refresh_can_pass_before_next_period(self):
        self.dll.queue.extend([(1,0,{}),(2,123456,{})])
        self.d.next()
        self.now+=.01
        with self.assertRaises(ValueError):
            self.d.feedback(bytes(12))
        self.assertIsNone(self.d.next())
        self.d.feedback(struct.pack("!BBHII",0x81,206,2,91,self.d.track.ssrc))
        self.assertEqual(self.d.next().frame,2)
        self.assertEqual(self.dll.requests[-1][-2],1)

    def test_bad_report_or_clock_closure(self):
        for loss in [float("inf"),float("nan"),-1,2,True]:
            with self.assertRaises(ValueError):
                LinkSample(10,loss,0,10,10)
        self.d.report(LinkSample(20,0,0,2,2))
        self.now-=1
        with self.assertRaisesRegex(ValueError,"non_monotonic"):
            self.d.next()
        self.assertTrue(self.s.closed)

    def test_revoke_or_concurrent_read_clears_recording(self):
        with self.s.record() as rec:
            self.dll.queue.extend([(1,0,{}),(2,332525,{})])
            self.d.next()
            self.s.next()
            self.now+=.05
            with self.assertRaisesRegex(RuntimeError,"multiple_video"):
                self.d.next()
            self.assertTrue(rec.closed)

    def test_check_runs_even_while_paced(self):
        d=self.s.delivery(97)
        self.s.check=Mock(side_effect=RuntimeError("revoked"))
        with self.assertRaisesRegex(RuntimeError,"revoked"):
            d.next()
        self.assertTrue(self.s.closed)
        self.dll.sky_codec_next.assert_not_called()


if __name__=="__main__":
    unittest.main()
