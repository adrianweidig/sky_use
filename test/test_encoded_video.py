"""Synthetic ctypes packet bridge and guarded local JPEG. No display or capture."""
import ctypes as C
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.encoded_video import EncodedStream, VideoOptions, _Result
from skydive_pipeline.native import Native


class Dummy:
    def __init__(self):
        self.sky_codec_open = Mock(side_effect=self.start)
        self.sky_codec_next = Mock(side_effect=self.next)
        self.sky_codec_close = Mock()
        self.queue = []
        self.requests = []

    def start(self, *args):
        self.start_args = args[:-1]
        args[-1]._obj.value = 83
        return 1

    def next(self, gen, token, last, key, bits, ptr, capacity, result):
        self.requests.append((gen, token, last, key, bits))
        row = self.queue.pop(0)
        if isinstance(row, int):
            return row
        seq, pts, extra = row
        body = b"\0\0\0\1\x65\xab\xcd"
        C.memmove(ptr, body, len(body))
        for name, value in dict(dict(length=len(body), path=1, key=key, bitrate=bits, pts=pts, age=2.2),
                                **extra).items():
            setattr(result._obj, name, value)
        return seq


class EncodedTests(unittest.TestCase):
    region = (20, 10, 640, 480)
    size = (320, 240)

    def test_ctypes_bridge_and_refresh(self):
        dll = Dummy()
        dll.queue.extend([(10, 0, {}), 0, (14, 333333, {"failure": -1, "path": 3, "bitrate": 4000000}),
                          (15, 666667, {})])
        self.assertEqual(C.sizeof(_Result), 40)
        with EncodedStream(dll, 7, self.region, self.size, VideoOptions(codec="hevc")) as stream:
            self.assertEqual(dll.start_args, (7, *self.region, *self.size, 30, 4000000, 60, 2, 1))
            packet = stream.next()
            self.assertTrue(packet.keyframe)
            self.assertNotIn("data=", repr(packet))
            self.assertEqual(packet.data, b"\x00\x00\x00\x01\x65\xab\xcd")
            self.assertEqual(bytes(stream.ptr[:8]), bytes(8))
            stream.set_bitrate(3000000)
            stream.request_keyframe()
            self.assertIsNone(stream.next())
            packet = stream.next()
            self.assertEqual(packet.path, "software")
            self.assertEqual(packet.bitrate, 4000000)
            self.assertEqual(packet.fallback_hresult, 0xffffffff)
            self.assertEqual(dll.requests[-1], (7, 83, 10, 1, 3000000))
            self.assertFalse(stream.next().keyframe)
            self.assertEqual((stream.skipped, stream.count), (3, 3))
        dll.sky_codec_close.assert_called_once_with(7, 83)
        self.assertIsNone(stream.ptr)
        with self.assertRaises(RuntimeError):
            stream.next()

    def test_closes_on_bad_packets(self):
        for bad in (-1, (4, 1, {}), (3, 0, {"key": 0}), (3, 0, {"length": 1 << 30}),
                    (3, 0, {"age": float("nan")}), (3, 0, {"age": -1}), (3, 0, {"path": 4}),
                    (3, 0, {"key": 7}), (3, 0, {"reserved": 3})):
            with self.subTest(bad=bad):
                dll = Dummy()
                dll.queue.append(bad)
                stream = EncodedStream(dll, 7, self.region, self.size)
                with self.assertRaises(RuntimeError):
                    stream.next()
                self.assertTrue(stream.closed)
                dll.sky_codec_close.assert_called_once_with(7, 83)

    def test_regression_and_guard_after_read(self):
        dll = Dummy()
        dll.queue = [(3, 0, {}), (4, 0, {})]
        stream = EncodedStream(dll, 7, self.region, self.size)
        stream.next()
        with self.assertRaises(RuntimeError):
            stream.next()
        dll.queue.append((3, 0, {}))
        guard = Mock(side_effect=(None, None, RuntimeError("cancelled")))
        stream = EncodedStream(dll, 7, self.region, self.size, check=guard)
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            stream.next()
        self.assertEqual(stream.count, 0)
        self.assertTrue(stream.closed)

    def test_validation(self):
        dll = Dummy()
        for bad in ({"fps": True}, {"fps": 121}, {"codec": "auto"}, {"jpeg_quality": -2},
                    {"bitrate": 2**32}, {"key_interval": 0}, {"path": "gpu?"}):
            with self.assertRaises(ValueError):
                VideoOptions(**bad)
        for size in [(63, 64), (99, 80), (900, 800), (320, True)]:
            with self.assertRaises(ValueError):
                EncodedStream(dll, 7, self.region, size)
        dll.sky_codec_open.assert_not_called()

    def test_native_entry_requires_same_generation(self):
        native = Native.__new__(Native)
        native.dll, native.check = Dummy(), Mock()
        native.call = Mock(return_value=dict(generation=7, encoded_region=True, foreground=True,
                                            window="fixture",bounds=[0,0,800,600]))
        with self.assertRaises(RuntimeError):
            native.encoded_stream(6, self.region, self.size)
        native.dll.sky_codec_open.assert_not_called()
        with native.encoded_stream(7, self.region, self.size) as stream:
            self.assertEqual(stream.token, 83)
            native.dll.queue.append((15,0,{}))
            native.call.return_value["foreground"]=False
            with self.assertRaisesRegex(RuntimeError,"source_changed"):
                stream.next()
            native.dll.sky_codec_next.assert_not_called()
            self.assertTrue(stream.closed)

    def test_native_surface_revoke_during_read_wipes_borrowed_buffer(self):
        state=dict(generation=7, nv12_region=True, foreground=True,
                   window="fixture",bounds=[0,0,800,600])
        native=Native.__new__(Native)
        native.check=Mock()
        native.call=Mock(return_value=state)
        native.dll=Mock()
        def fake_read(*args):
            C.memset(args[8],37,args[9])
            args[10]._obj.value=0.1
            args[11]._obj.value=1
            state["bounds"][0]+=1
            return 10
        native.dll.sky_region_nv12.side_effect=fake_read
        for region in [(0,0,800,600),(700,280,256,256)]:
            with self.assertRaisesRegex(ValueError,"invalid_video_crop"):
                native.video_stream(7,region,self.size)
        with native.video_stream(7,self.region,self.size) as stream:
            with self.assertRaisesRegex(RuntimeError,"source_changed"):
                stream.next()
            self.assertTrue(stream.closed)
            self.assertFalse(any(stream.pixels))

    def test_jpeg_in_memory(self):
        from PIL import Image
        dummy = Mock()
        dummy.frame, dummy.age_ms = 9, 0.
        dummy.pixels = bytearray([0, 0, 255, 255] * (63 * 55))
        dummy.next.return_value = dummy.pixels
        dll = Dummy()
        with patch("skydive_pipeline.encoded_video.RegionStream", return_value=dummy):
            with EncodedStream(dll, 7, self.region, (63, 55), VideoOptions(codec="jpeg")) as s:
                result = s.next()
                self.assertTrue(result.keyframe)
                with Image.open(BytesIO(result.data)) as image:
                    self.assertEqual(image.size, (63, 55))
                    self.assertGreater(image.getpixel((4, 8))[0], 250)
                with self.assertRaises(ValueError):
                    s.set_bitrate(4000000)
        self.assertFalse(any(dummy.pixels))
        dll.sky_codec_open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
