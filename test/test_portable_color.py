"""Only unambiguous solid controls should produce a target centre."""
from pathlib import Path
import sys
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from portable_targets import color

FILL = "#24e598"
STEP = dict(target="test",colors={"test":FILL})


class ColorTarget(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB",(190,160))
        self.draw = ImageDraw.Draw(self.image)

    def test_round_controls_and_rectangles(self):
        for shape in ("ellipse", "rectangle", "rounded_rectangle"):
            for extra in (0, 1):
                with self.subTest(shape=shape, extra=extra):
                    self.draw.rectangle((0,0,189,159),fill="black")
                    getattr(self.draw, shape)((18,25,117+extra,112+extra),fill=FILL)
                    box = color(self.image,(30,15),STEP)["box"]
                    self.assertEqual(box,[48,40,100+extra,88+extra])

    def test_refuse_separate_controls_in_either_direction(self):
        for x,y in ((80,0),(0,80),(80,80)):
            with self.subTest(x=x,y=y):
                self.draw.rectangle((0,0,189,159),fill="black")
                self.draw.rectangle((4,4,73,73),fill=FILL)
                self.draw.rectangle((4+x,4+y,73+x,73+y),fill=FILL)
                with self.assertRaises((ValueError,RuntimeError)):
                    color(self.image,(0,0),STEP)

    def test_hole_and_second_dot(self):
        for x,y in ((42,37),(80,80),(83,27),(154,80)):
            with self.subTest(x=x,y=y):
                self.draw.rectangle((0,0,189,159),fill="black")
                self.draw.rectangle((10,20,150,144),fill=FILL)
                self.draw.point((x,y),fill=FILL if x>150 else "black")
                with self.assertRaises((ValueError,RuntimeError)):
                    color(self.image,(0,0),STEP)

    def test_refuse_touching_disks_with_a_narrow_bridge(self):
        self.draw.ellipse((25,10,95,80),fill=FILL)
        self.draw.ellipse((25,78,95,148),fill=FILL)
        with self.assertRaises((ValueError,RuntimeError)):
            color(self.image,(0,0),STEP)


if __name__ == "__main__":
    unittest.main()
