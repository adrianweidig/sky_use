"""Reproduce a rotating dial with nearby matching icons and transient highlights."""
from math import atan2, cos, degrees, hypot, radians, sin
from pathlib import Path
import sys
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.steering import VisualServo


SIZE = (420, 316)
ORIGIN = (210, 158)
HIDDEN = (36, 37)
FPS = 40


def frame(i):
    """Return BGRA and the independently specified angle of the central pointer."""
    cx, cy = ORIGIN
    angle = radians(-90 + 2.8*i)
    brightness = .60 if 18 <= i < 31 else 1.0
    bg, fg, tick, light = [tuple(round(c*brightness) for c in rgb) for rgb in
                           ((24, 31, 45), (255, 195, 91), (48, 62, 79), (154, 222, 243))]
    image = Image.new("RGBA", (2*SIZE[0], 2*SIZE[1]), bg)
    draw = ImageDraw.Draw(image)

    def point(a, u, v=0, x=cx, y=cy):
        return round(2*(x+u*cos(a)-v*sin(a))), round(2*(y+u*sin(a)+v*cos(a)))

    def pointer(a, x, y):
        draw.polygon([point(a, u, v, x, y) for u, v in
                      ((24, 0), (-12, -11), (-8, 0), (-12, 11))], fill=fg)

    for k in range(36):
        a = radians(k*10)
        draw.line((point(a, 129), point(a, 136)), fill=tick, width=3)
    # Two equally colored pointers cross one another above the selected axis.
    # The central pointer is never geometrically interchangeable with either.
    if 28 <= i < 92:
        for side in (-1, 1):
            step = side*(i-60)
            pointer(angle+side*.4, cx+3*step, cy-74+step)
    if i not in HIDDEN:
        pointer(angle, cx, cy)
    # An optical indication for one frame and another for two frames.
    if i in (72, 73, 80):
        x, y = point(angle, 44 + 9*(i % 2))
        draw.ellipse((x-9, y-9, x+9, y+9), fill=light)
    return bytearray(image.resize(SIZE, Image.Resampling.BOX).tobytes("raw", "BGRA")), angle


class ClutterTests(unittest.TestCase):
    def test_selected_pointer_survives_clutter(self):
        controller = VisualServo(SIZE, {"origin": [500, 500], "axis": "angle",
                                        "negative": "b", "positive": "v"}, {"b", "v"})
        missing, wrong, hidden_lock = [], [], []
        right, offsets, errors = {}, [], []
        for i in range(96):
            pixels, expected = frame(i)
            state = controller.observe(pixels, i/FPS)
            if i in HIDDEN:
                if state["marker_visible"]:
                    hidden_lock.append(i)
                continue
            if not state["marker_visible"]:
                missing.append(i)
                continue
            marker = controller.current
            offset = hypot(marker.x-ORIGIN[0], marker.y-ORIGIN[1])
            diff = controller.last_angle-expected
            error = abs(degrees(atan2(sin(diff), cos(diff))))
            offsets.append(offset)
            errors.append(error)
            if offset <= 8 and error <= 16:
                right[i] = marker.id
            else:
                wrong.append((i, marker.id, round(offset, 1), round(error, 1)))
        report = controller.report()
        controller.release()
        after = next((i for i in right if i > HIDDEN[-1]), None)
        recovery = (after-HIDDEN[-1]-1) if after is not None else None
        print("Pointer association", {
            "correct": len(right), "visible": 96-len(HIDDEN), "lost_frames": missing,
            "wrong_frames": wrong, "visible_while_hidden": hidden_lock,
            "marker_ids": sorted(set(right.values())), "recovery_frames": recovery,
            "max_center_error_px": round(max(offsets, default=0), 2),
            "max_bearing_error_deg": round(max(errors, default=0), 2),
            "spurious_feedback_samples": report["feedback_samples"],
        }, flush=True)
        with self.subTest(metric="association"):
            self.assertFalse(wrong)
            self.assertLessEqual(len(missing), 2)
        with self.subTest(metric="occlusion"):
            self.assertFalse(hidden_lock)
            self.assertIsNotNone(recovery)
            self.assertLessEqual(recovery, 2)
        with self.subTest(metric="short-lived indications"):
            self.assertEqual(report["feedback_samples"], 0)


if __name__ == "__main__":
    unittest.main()
