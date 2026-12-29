"""Synthetic native motion stream only. No desktop, IPC or capture."""
import ctypes as C
from pathlib import Path
import struct
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from continuous import NativeEncoder


class GridTests(unittest.TestCase):
    def encoder(self, rows, *, legacy=False):
        gate, done = threading.Event(), threading.Event()
        iterator = iter(rows)

        def read(gen, seq, ptr, *size):
            row = next(iterator, None)
            if row is None:
                done.set()
                gate.wait(2)
                return 0
            if type(row) is int:
                return row
            if legacy:
                data = struct.pack("<II", *row[:2]) + bytes([row[2], 0, 0, 255])*(320*192)
                C.memmove(ptr, data, len(data))
            else:
                self.assertEqual(size, (64,))
                ptr[:] = list(row[:4]) + [row[4]]*60
            return 1

        dll = SimpleNamespace(sky_frame=Mock(side_effect=read))
        if not legacy:
            dll.sky_motion_grid = Mock(side_effect=read)
        encoder = NativeEncoder(dll)
        self.addCleanup(encoder.close)
        self.addCleanup(gate.set)
        if rows and type(rows[-1]) is int and rows[-1] < 0:
            encoder.job.join(2)
        else:
            self.assertTrue(done.wait(2))
        return encoder, dll

    def test_native_cells_and_drops(self):
        reader, dll = self.encoder([(4, 9, 1, 120, 0), (4, 14, 1, 200, 125)])
        report = reader.report()
        self.assertEqual(report["skipped"], 4)
        self.assertEqual(report["motion_method"], "d3d11")
        self.assertEqual(report["readback_bytes"], 240)
        self.assertGreaterEqual(report["compute_ms"], .16)
        self.assertEqual(reader.wait(4, after=9, threshold=.1, timeout=.1)["frame"], 14)
        dll.sky_frame.assert_not_called()

    def test_reset_after_switch(self):
        reader, _ = self.encoder([(4, 2, 1, 100, 0), (4, 4, 1, 100, 23), (7, 1, 2, 200, 0)])
        self.assertEqual(reader.report()["motion_method"], "warp")
        self.assertEqual(list(reader.recent), [(1, [0.]*60)])
        self.assertFalse(any(reader.changes))

    def test_failure_does_not_reopen(self):
        for row in ((7, 1, 2, 100, 5), (7, 1, 3, 10, 0), (5, 1, 1, 0, 256), (5, 1, 1, 0, 0), -1):
            reader, dll = self.encoder([(5, 1, 1, 100, 0), row, -1])
            self.assertEqual(reader.report()["state"], "error")
            self.assertEqual(dll.sky_motion_grid.call_count, 2)
            dll.sky_frame.assert_not_called()

    def test_old_library(self):
        reader, _ = self.encoder([(1, 1, 0), (1, 2, 255)], legacy=True)
        self.assertEqual(reader.report()["motion_method"], "pillow")
        self.assertEqual(reader.report()["readback_bytes"], 245760)
        self.assertEqual(reader.recent[-1], (2, [1.]*60))


if __name__ == "__main__":
    unittest.main()
