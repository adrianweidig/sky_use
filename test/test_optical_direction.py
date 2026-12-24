"""Verify the polarity of a continuously rotating, fully visible dial pointer."""
from math import atan2, ceil, cos, degrees, radians, sin
from pathlib import Path
import sys
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.steering import VisualServo


SIZE = (280, 240)
FPS = 40
WARMUP = 8
SAMPLES = 96


def image_at(angle, effect, i):
    """Render optical disturbances behind the opaque pointer, never across it."""
    w, h = SIZE
    image = Image.new("RGBA", (2*w, 2*h), (22, 30, 42))
    draw = ImageDraw.Draw(image)

    def point(u, v=0, a=angle):
        return (round(w + 2*(u*cos(a) - v*sin(a))),
                round(h + 2*(u*sin(a) + v*cos(a))))

    for k in range(36):
        a = radians(k*10)
        draw.line((point(97, a=a), point(105, a=a)), (46, 54, 68), width=3)

    outline = [point(u, v) for u, v in ((26, 0), (-13, -11), (-9, 0), (-13, 11))]
    if effect == "trail" and i >= 0 and i % 16 in (6, 7):
        # A two-frame narrow reflection extending behind the broad end.
        draw.line((point(-6), point(-30 if i % 16 == 6 else -34)),
                  (136, 226, 255), width=6)
    if effect == "rim" and i >= 0:
        # Alternating illumination of the leading and trailing edges.
        bright, dim = (180, 236, 255), (40, 54, 69)
        front, back = (bright, dim) if (i // 6) % 2 else (dim, bright)
        draw.line([outline[-1], *outline[:2]], front, width=9)
        draw.line(outline[1:], back, width=9)
    draw.polygon(outline, fill=(232, 198, 108))
    return bytearray(image.resize(SIZE, Image.Resampling.BOX).tobytes("raw", "BGRA"))


class OpticalDirectionTests(unittest.TestCase):
    def test_polarity_through_reflections_and_edge_lighting(self):
        for effect in ("trail", "rim"):
            for sign in (-1, 1):
                with self.subTest(effect=effect, rotation=sign):
                    servo = VisualServo(SIZE, {"axis": "angle", "origin": [500, 500],
                                               "negative": "j", "positive": "k"}, {"j", "k"})
                    errors, missed = {}, []
                    for i in range(-WARMUP, SAMPLES):
                        # Exactly one turn per measured sequence, including the angle wrap.
                        expected = radians(37 + sign*360*i/SAMPLES)
                        state = servo.observe(image_at(expected, effect, i), (i+WARMUP)/FPS)
                        if i < 0:
                            continue
                        if not state["marker_visible"]:
                            missed.append(i)
                            continue
                        delta = servo.last_angle - expected
                        errors[i] = abs(degrees(atan2(sin(delta), cos(delta))))
                    servo.release()
                    reversed_frames = [i for i, err in errors.items() if err >= 145]
                    wrong_half = [i for i, err in errors.items() if err > 90]
                    ordered = sorted(errors.values()) or [180]
                    p95 = ordered[ceil(.95*len(ordered))-1]
                    print(effect, sign, {"tracked": len(errors), "missed": missed,
                          "near_180": reversed_frames, "over_90": wrong_half,
                          "p95_deg": round(p95, 2), "max_deg": round(ordered[-1], 2)},
                          flush=True)
                    # Permit abstention during all six two-frame bursts and a
                    # short recovery. Reported angles must stay in the correct half.
                    self.assertGreaterEqual(len(errors), .8*SAMPLES)
                    self.assertFalse(wrong_half)
                    self.assertLessEqual(p95, 30)


if __name__ == "__main__":
    unittest.main()
