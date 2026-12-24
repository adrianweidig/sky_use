"""Black-box visual tracking checks. Inputs consist solely of timed BGRA frames."""
from dataclasses import dataclass
from math import hypot, isfinite
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.motion import Tracker, library


class LibraryArchitecture(unittest.TestCase):
    def test_select_process_abi_on_emulated_windows(self):
        root=Path(__file__).resolve().parents[1]/"scripts"
        for abi,folder in (("win-amd64",root/"x64"),("win-arm64",root)):
            with self.subTest(abi=abi), patch("platform.machine",return_value="ARM64"), \
                    patch("sysconfig.get_platform",return_value=abi),patch("ctypes.WinDLL",create=True) as load:
                for name in ("features.dll","stream-31.dll"):
                    library(name)
                    load.assert_called_with(str(folder/name))


@dataclass(frozen=True)
class Shape:
    center: tuple
    size: tuple
    velocity: tuple
    color: str
    primitive: str = "ellipse"
    hollow: bool = False

    def position(self, t, offset=(0, 0)):
        return tuple(round(p + v*t + shift)
                     for p, v, shift in zip(self.center, self.velocity, offset))


def frame(size, background, shapes, t, offset=(0, 0), cover=None):
    """Render at double resolution so boundaries also contain intermediate tones."""
    image = Image.new("RGBA", tuple(2*n for n in size), background)
    draw = ImageDraw.Draw(image)
    for shape in shapes:
        x, y = shape.position(t, offset)
        w, h = shape.size
        bounds = (2*x-w, 2*y-h, 2*x+w-1, 2*y+h-1)
        visual = (dict(outline=shape.color, width=4) if shape.hollow
                  else dict(fill=shape.color))
        if shape.primitive == "ellipse":
            draw.ellipse(bounds, **visual)
        else:
            draw.rounded_rectangle(bounds, radius=min(10, w//2, h//2), **visual)
    if cover is not None:
        draw.rectangle(tuple(round(2*p) for p in cover), fill=background)
    rgb = image.resize(size, Image.Resampling.BOX)
    return bytearray(rgb.tobytes("raw", "BGRA"))


class MotionStreamTests(unittest.TestCase):
    def run_scene(self, size, background, shapes, times, offsets=None, covers=None):
        tracker = Tracker(*size)
        for i, t in enumerate(times):
            shift = offsets[i % len(offsets)] if offsets else (0, 0)
            cover = covers.get(i) if covers else None
            pixels = frame(size, background, shapes, t, shift, cover)
            observations = list(tracker.update(pixels, t))
            self.assertEqual(len(observations), len({o.id for o in observations}),
                             f"Duplicate track ID in frame {i}")
            for o in observations:
                self.assertTrue(all(isfinite(v) for v in (o.x, o.y, o.w, o.h, o.vx, o.vy)))
                self.assertGreater(min(o.w, o.h, o.seen), 0)
            yield i, observations, [s.position(t, shift) for s in shapes]

    def match(self, observations, expected, shape):
        x, y = expected
        self.assertTrue(observations, f"No track for visible target at {expected}")
        distance = lambda o: hypot(o.x-x, o.y-y)
        chosen = min(observations, key=distance)
        self.assertLessEqual(distance(chosen), max(3, min(shape.size)*.20),
                             f"Target at {expected}, closest track {(chosen.x, chosen.y)}")
        for measured, true in zip((chosen.w, chosen.h), shape.size):
            self.assertAlmostEqual(measured, true, delta=max(4, .30*true))
        return chosen

    def check_speed(self, observed, expected, tolerance=.25):
        error = hypot(observed.vx-expected[0], observed.vy-expected[1])
        self.assertLessEqual(error, max(10, tolerance*hypot(*expected)),
                             f"Velocity {(observed.vx, observed.vy)} vs {expected} px/s")

    def test_featureless_background_has_no_target(self):
        for background in ("#fcfbf8", "#0b1325", "#526565"):
            with self.subTest(background=background):
                for _, tracks, _ in self.run_scene((320, 240), background, (), [0, .04, .08]):
                    self.assertFalse(tracks)

    def test_contrast_scale_aspect_and_shape(self):
        cases = [
            ((320, 240), "#fcf7f0", "#263769", (16, 16), "ellipse", False),
            ((640, 360), "#282038", "#ffba5c", (68, 34), "rectangle", True),
            ((360, 640), "#0d2138", "#d0effc", (26, 44), "rectangle", False),
            ((512, 512), "#eaf7e6", "#952458", (38, 38), "ellipse", True),
            ((768, 320), "#191919", "#eeeeee", (48, 24), "ellipse", False),
        ]
        for size, bg, fg, extent, primitive, hollow in cases:
            with self.subTest(size=size, primitive=primitive, hollow=hollow):
                shape = Shape((size[0]//3, size[1]//2), extent, (90, -30), fg,
                              primitive, hollow)
                for i, tracks, pos in self.run_scene(size, bg, [shape], [k/30 for k in range(13)]):
                    if i == 5:
                        obj = self.match(tracks, pos[0], shape)
                        first_id, first_seen = obj.id, obj.seen
                    if i == 12:
                        obj = self.match(tracks, pos[0], shape)
                        self.assertEqual(obj.id, first_id)
                        self.assertGreater(obj.seen, first_seen)
                        self.check_speed(obj, shape.velocity)

    def test_nonuniform_frame_intervals_use_elapsed_seconds(self):
        times = [0, .016, .050, .082, .098, .165, .20, .216, .25, .317, .333, .4, .45, .5]
        shape = Shape((270, 72), (24, 24), (-120, 80), "#10252f")
        for i, tracks, pos in self.run_scene((400, 300), "#ffdfb8", [shape], times):
            if i == 4:
                first_id = self.match(tracks, pos[0], shape).id
            if i == len(times)-1:
                obj = self.match(tracks, pos[0], shape)
                self.assertEqual(obj.id, first_id)
                self.check_speed(obj, shape.velocity)

    def test_motion_under_camera_jitter(self):
        shapes = [Shape((100, 110), (24, 26), (120, 0), "#efc675"),
                  Shape((410, 195), (32, 32), (-90, 60), "#fcf7e8", "rectangle", True)]
        offsets = [(0, 0), (-2, 1), (2, -2), (-1, 2), (1, -1), (0, 0)]
        times = [i/30 for i in range(24)]
        for i, tracks, pos in self.run_scene((512, 288), "#1c3032", shapes, times, offsets):
            if i not in (5, 11, 17, 23):
                continue
            targets = [self.match(tracks, p, obj) for obj, p in zip(shapes, pos)]
            ids = [t.id for t in targets]
            self.assertNotEqual(ids[0], ids[1])
            if i == 5:
                first_ids = ids
            else:
                self.assertEqual(ids, first_ids)
            if i == 23:
                for obj, truth in zip(targets, shapes):
                    self.check_speed(obj, truth.velocity, tolerance=.35)

    def test_short_occlusion_keeps_identity(self):
        shape = Shape((80, 120), (22, 24), (120, 30), "#60276b", "rectangle")
        covers = {i: (96, 100, 144, 151) for i in (8, 9)}
        times = [i/30 for i in range(17)]
        for i, tracks, pos in self.run_scene((368, 264), "#faf2e2", [shape], times, covers=covers):
            if i == 7:
                obj = self.match(tracks, pos[0], shape)
                first_id, seen = obj.id, obj.seen
            elif i == 16:
                obj = self.match(tracks, pos[0], shape)
                self.assertEqual(obj.id, first_id)
                self.assertGreater(obj.seen, seen)
                self.check_speed(obj, shape.velocity)


if __name__ == "__main__":
    unittest.main()
