"""Offline tests for platform capture callbacks and the shared RegionStream API."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import portable_stream as stream
from skydive_pipeline.frames import RegionStream

SIZE = (23, 17)
FULL = (0, 0, *SIZE)


def bgra(x, y):
    return bytes((x + 5, y + 71, 220 - x - y, 255))


def pixels(rect=FULL):
    left, top, width, height = rect
    return b"".join(bgra(x, y) for y in range(top, top + height)
                    for x in range(left, left + width))


class PortableStream(unittest.TestCase):
    def setUp(self):
        self.feed = stream.Feed(7, SIZE)
        self.addCleanup(self.feed.close)

    def test_bgra_layout_and_stride_at_offset_boundaries(self):
        self.feed.push(pixels())
        for region in (FULL, (2, 1, 7, 9), (15, 3, 8, 8), (3, 12, 9, 5), (19, 13, 4, 4)):
            with self.subTest(region=region):
                view = RegionStream(self.feed, 7, region)
                raw = view.next()
                self.assertIsInstance(raw, bytearray)
                self.assertEqual(view.size, region[2:])
                self.assertEqual(len(raw), region[2] * region[3] * 4)
                expected = pixels(region)
                for channel in range(4):
                    self.assertEqual(raw[channel::4], expected[channel::4], f"BGRA channel {channel}")

    def test_downscaling_takes_place_after_the_requested_crop(self):
        region = (9, 5, 14, 12)
        ink = bytes((83, 171, 210, 255))
        raw = b"".join(ink if x >= 9 and y >= 5 else bgra(x, y)
                       for y in range(SIZE[1]) for x in range(SIZE[0]))
        self.feed.push(raw)
        view = RegionStream(self.feed, 7, region, (7, 4))
        self.assertEqual(view.next(), ink * 28)
        self.assertEqual(view.size, (7, 4))
        self.assertEqual(self.feed.read().crop(region).getpixel((0, 0)), (210, 171, 83))

    def test_consumer_and_producer_cannot_modify_another_readers_frame(self):
        source = bytearray(pixels())
        self.feed.push(source)
        source[:] = bytes(len(source))
        first = RegionStream(self.feed, 7, FULL)
        second = RegionStream(self.feed, 7, FULL)
        first.next()[0] = 0
        self.assertEqual(second.next()[0], 5)
        self.assertEqual(self.feed.read().pixels, pixels())

    def test_slow_reader_skips_intermediate_frames_and_late_capture_is_ignored(self):
        fast = RegionStream(self.feed, 7, FULL)
        slow = RegionStream(self.feed, 7, FULL)
        for i in range(1, 6):
            self.feed.push(bytes((i, 2, 3, 255)) * (SIZE[0] * SIZE[1]), at=100 + i)
            self.assertEqual(fast.next()[0], i)
            if i == 1:
                self.assertEqual(slow.next()[0], 1)
        self.feed.push(pixels(), at=102)
        self.assertEqual(slow.next()[0], 5)
        self.assertEqual((slow.frame, slow.count, slow.skipped), (5, 2, 3))
        self.assertEqual((fast.frame, fast.count, fast.skipped), (5, 5, 0))
        self.assertIsNone(self.feed.read(after=5, timeout=0))

    def test_age_is_measured_from_capture_and_timeout_never_replays_a_frame(self):
        view = RegionStream(self.feed, 7, FULL)
        self.assertIsNone(view.next())
        with patch.object(stream, "clock", return_value=100):
            self.feed.push(pixels(), at=99.625)
            self.assertIsNotNone(view.next())
            self.assertEqual(view.age_ms, 375)
            self.assertIsNone(view.next())
            self.assertEqual((view.frame, view.count), (1, 1))
            self.feed.push(pixels())
            self.assertIsNotNone(view.next())
            self.assertEqual(view.age_ms, 0)

    def test_old_generation_and_closed_view_cannot_follow_a_new_capture(self):
        old = RegionStream(self.feed, 7, FULL)
        with self.assertRaises(RuntimeError):
            RegionStream(self.feed, 8, FULL)
        self.feed.push(pixels())
        self.feed.close("Focus lost")
        self.feed.close("Later reason")
        self.feed.push(pixels())
        self.assertTrue(self.feed.sky_watch(0))
        with self.assertRaisesRegex(RuntimeError, "Focus lost"):
            old.next()
        replacement = stream.Feed(8, SIZE)
        self.addCleanup(replacement.close)
        replacement.push(pixels())
        with self.assertRaises(RuntimeError):
            RegionStream(replacement, 7, FULL)
        self.assertIsNotNone(RegionStream(replacement, 8, FULL).next())

    def test_parallel_waiters_wake_on_publication_and_shutdown(self):
        # Taking the condition before setting each event ensures the publisher
        # cannot pass the last reader until that reader is waiting.
        def wait_for_frame(after, ready):
            with self.feed.lock:
                ready.set()
                return self.feed.read(after=after, timeout=5)

        with ThreadPoolExecutor(max_workers=4) as pool:
            for after in (0, 1):
                gates = [Event() for _ in range(4)]
                reads = [pool.submit(wait_for_frame, after, gate) for gate in gates]
                self.assertTrue(all(gate.wait(2) for gate in gates))
                if after == 0:
                    self.feed.push(pixels())
                    self.assertEqual([reader.result(2).frame for reader in reads], [1] * 4)
                else:
                    self.feed.close("Stopped")
                    for reader in reads:
                        with self.assertRaisesRegex(RuntimeError, "Stopped"):
                            reader.result(2)

    def test_closing_during_crop_cancels_the_in_flight_delivery(self):
        view = RegionStream(self.feed, 7, FULL)
        self.feed.push(pixels())
        entered, release = Event(), Event()
        crop = stream.Frame.crop

        def delayed(frame, *args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("Crop gate was not released")
            return crop(frame, *args, **kwargs)

        with patch.object(stream.Frame, "crop", delayed), ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(view.next)
            try:
                self.assertTrue(entered.wait(2))
                self.feed.close("Stopped during crop")
            finally:
                release.set()
            with self.assertRaises(RuntimeError):
                result.result(2)
        self.assertEqual((view.frame, view.count), (0, 0))

    def test_invalid_regions_dimensions_and_upscaling_are_rejected(self):
        for size in ((7, 20), (10, False), (8000, 5000)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                stream.Feed(7, size)
        for rect in ((0, 0, 3, 4), (0, 0, 4), (-1, 0, 9, 9), (False, 0, 9, 9),
                     (0, 1.5, 10, 10), (16, 0, 8, 8), (0, 10, 8, 8)):
            with self.subTest(rect=rect), self.assertRaises(ValueError):
                RegionStream(self.feed, 7, rect)
        for output in ((3, 4), (9, 8), (8, 9), (8, 8.0)):
            with self.subTest(output=output), self.assertRaises(ValueError):
                RegionStream(self.feed, 7, (2, 3, 8, 8), output)

    def test_wrong_pixel_count_stops_stream_and_invalidates_previous_image(self):
        for bad in (b"", pixels()[:-1], pixels() + b"x"):
            with self.subTest(length=len(bad)):
                feed = stream.Feed(7, SIZE)
                feed.push(pixels())
                feed.push(bad)
                self.assertTrue(feed.sky_watch(0))
                with self.assertRaises(RuntimeError):
                    feed.read(timeout=0)

    def test_nonfinite_capture_time_cannot_poison_future_frame_order(self):
        for at in (float("inf"), float("-inf"), float("nan")):
            with self.subTest(time=at):
                feed = stream.Feed(7, SIZE)
                try:
                    feed.push(pixels(), at=at)
                except ValueError:
                    pass
                if not feed.sky_watch(0):
                    self.assertTrue(feed.read(timeout=0) is None, "Nonfinite frame was published")
                    feed.push(pixels(), at=1)
                    self.assertEqual(feed.read(timeout=0).at, 1)


if __name__ == "__main__":
    unittest.main()
