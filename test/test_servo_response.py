"""Deterministic, closed-loop response of a free rotary dial.

The only observation passed to VisualServo is an antialiased BGRA image.
The plant and its independent error measurements use the actual dial angle.
Simulated delay is command-to-first-visible-motion, in whole observation periods.
"""
from collections import deque
from dataclasses import dataclass
from math import asin, atan2, ceil, cos, degrees, pi, radians, sin
from pathlib import Path
from statistics import median
import sys
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.steering import VisualServo


SIZE = (384, 320)
KEYS = ("j", "k")
RADIUS = 13
WARMUP = 1.5
MEASURE = 5.0


@dataclass(frozen=True)
class Trial:
    name: str
    fps: int
    lag: int
    rate: float                 # degrees/s under sustained input
    heading: float              # center of the optical sweep, degrees
    initial_offset: float
    palette: tuple              # background, pointer, target (RGB tuples)


TRIALS = (
    Trial("dark", 40, 2, 145, 15, -80,
          ((23, 34, 51), (227, 236, 250), (246, 184, 71))),
    Trial("bright", 40, 3, 145, 15, -80,
          ((241, 238, 224), (45, 28, 94), (15, 103, 71))),
    Trial("gray-wrap", 50, 4, 175, 177, 82,
          ((66, 66, 66), (230, 230, 230), (176, 176, 176))),
)


def target_at(trial, t):
    # Slow bearing variation plus radial motion near the turning points.
    return radians(trial.heading + 26*sin(1.7*t)), 118 + 7*sin(2.4*t)


def dial_frame(trial, t, pointer):
    bearing, distance = target_at(trial, t)
    light = 1 + .045*sin(3.2*t)
    bg, needle, marker = (tuple(min(255, round(v*light)) for v in color)
                          for color in trial.palette)
    width, height = SIZE
    image = Image.new("RGBA", (width*2, height*2), bg)
    draw = ImageDraw.Draw(image)

    def point(a, x, y=0):
        return (round(width + 2*(x*cos(a) - y*sin(a))),
                round(height + 2*(x*sin(a) + y*cos(a))))

    # Static, low-contrast instrument markings.
    ticks = tuple(v+16 if v < 128 else v-16 for v in bg)
    for i in range(48):
        a = i*pi/24
        draw.line((point(a, 143 if i % 4 else 140), point(a, 149)), ticks, width=2)
    draw.polygon([point(pointer, x, y) for x, y in
                  ((25, 0), (-13, -12), (-8, 0), (-13, 12))], fill=needle)
    x, y = point(bearing, distance)
    r = 2*RADIUS
    draw.ellipse((x-r, y-r, x+r, y+r), fill=marker)
    return bytearray(image.resize(SIZE, Image.Resampling.BOX).tobytes("raw", "BGRA"))


def controller():
    return VisualServo(SIZE, {"origin": [500, 500], "axis": "angle",
                              "negative": KEYS[0], "positive": KEYS[1]}, set(KEYS))


def measure(trial):
    servo = controller()
    pointer = radians(trial.heading + trial.initial_offset)
    delayed = deque([0] * trial.lag)
    errors, radii, actuations = [], [], []
    locked = 0
    for i in range(round((WARMUP+MEASURE)*trial.fps)):
        t = i/trial.fps
        pointer += radians(trial.rate)*delayed.popleft()/trial.fps
        state = servo.observe(dial_frame(trial, t, pointer), t)
        keys = servo.act(KEYS, t)
        if keys not in ((), KEYS[:1], KEYS[1:]):
            raise AssertionError(f"Unexpected direction combination at {t}s: {keys}")
        direction = int(KEYS[1] in keys)-int(KEYS[0] in keys)
        delayed.append(direction)
        if t < WARMUP:
            continue
        if state["marker_visible"] and state["motion_target"]:
            locked += 1
        bearing, distance = target_at(trial, t)
        error = atan2(sin(bearing-pointer), cos(bearing-pointer))
        radius = asin(RADIUS/distance)
        errors.append(abs(degrees(error)))
        radii.append(abs(error)/radius)
        if direction:
            actuations.append((i, direction))
    reversals = [j-i for (i, a), (j, b) in zip(actuations, actuations[1:]) if a != b]
    fitted = servo.report()
    servo.release()
    n = len(errors)
    return {
        "delay_ms": round(trial.lag*1000/trial.fps, 1),
        "delay_estimate_ms": fitted["delay_ms"],
        "rate_estimate_deg_s": round(degrees(fitted["gain"]), 1),
        "lock_pct": 100*locked/n,
        "median_deg": median(errors),
        "p95_deg": sorted(errors)[ceil(.95*n)-1],
        "median_radii": median(radii),
        "p95_radii": sorted(radii)[ceil(.95*n)-1],
        "on_target_pct": 100*sum(r <= 1 for r in radii)/n,
        "reversals_s": len(reversals)/MEASURE,
        "premature_reversals_s": sum(gap < trial.lag for gap in reversals)/MEASURE,
    }


class ServoResponseTests(unittest.TestCase):
    def test_following_after_response_delay(self):
        for trial in TRIALS:
            values = measure(trial)
            print(trial.name, {k: round(v, 2) for k, v in values.items()}, flush=True)
            # Express error tolerances relative to the actual angular target radius.
            with self.subTest(scene=trial.name, metric="lock"):
                self.assertGreaterEqual(values["lock_pct"], 90)
            with self.subTest(scene=trial.name, metric="accuracy"):
                self.assertLessEqual(values["median_radii"], 2)
                self.assertLessEqual(values["p95_radii"], 3)
            # The goal reverses approximately once every 1.85 seconds. Allow
            # corrections but reject repeated hunting faster than visual feedback.
            with self.subTest(scene=trial.name, metric="chatter"):
                self.assertLessEqual(values["reversals_s"], 3)
                self.assertLessEqual(values["premature_reversals_s"], 1)

    def test_permissions_change_while_response_is_still_pending(self):
        trial = TRIALS[1]
        servo = controller()
        pointer = radians(trial.heading + trial.initial_offset)
        pending = deque([0]*trial.lag)
        held_before_withdrawal = False
        moved_without_new_input = False
        for i in range(40):
            t = i/trial.fps
            motion = pending.popleft()
            pointer += radians(trial.rate)*motion/trial.fps
            servo.observe(dial_frame(trial, t, pointer), t)
            allowed = (KEYS, (), KEYS[:1], KEYS[1:])[(i//8) % 4]
            keys = servo.act(allowed, t)
            self.assertTrue(set(keys) <= set(allowed))
            self.assertLessEqual(len(keys), 1)
            if not allowed:
                self.assertEqual(keys, ())
                moved_without_new_input |= bool(motion)
            if i < 8:
                held_before_withdrawal |= bool(keys)
            pending.append(int(KEYS[1] in keys)-int(KEYS[0] in keys))
        servo.release()
        self.assertTrue(held_before_withdrawal and moved_without_new_input)


if __name__ == "__main__":
    unittest.main()
