"""Only generated JPEG fixtures. No desktop, native input, client or transport."""
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from portable_input import validate
    from skydive_pipeline.anchors import Anchors
    from skydive_pipeline.preview_target import ChangedTarget, MissingTarget
    from skydive_pipeline.skydive_interop import Review, review_pointer
finally:
    sys.path.pop(0)


def fixture(*, shift=0, blank=False):
    image = Image.new("RGB", (192, 96), "white")
    if not blank:
        draw = ImageDraw.Draw(image)
        draw.rectangle((18, 18, 45, 50), fill="black")
        draw.ellipse((140 + shift, 40, 170 + shift, 72), fill="blue")
    buf = BytesIO()
    image.save(buf, format="JPEG")
    return buf.getvalue()


STAMP = 4000000000000
MOVE = dict(type="move", x=30, y=32)
DRAG = {"type": "drag", "from": {"x": 30, "y": 32}, "to": {"x": 154, "y": 56}}


def update(op="ready", **fields):
    return {"op": op, "command_id": "demo-1", "input_video_capture_ntp_ms": STAMP, **fields}


class PointerReviewTests(unittest.TestCase):
    def setUp(self):
        self.anchors = Anchors()
        self.state = dict(window="1.2", generation=3, bounds=[-250, 12, 640, 480], foreground=True)
        self.region = [10, 20, 384, 192]
        self.image = fixture()
        view = self.anchors.preview(self.state, self.region, self.image)
        self.context = dict(anchors=self.anchors, anchor=view["anchor"], state=self.state,
                            current_jpeg=self.image, capture_ms=STAMP,
                            coordinates="preview_pixels", safety_outcome="allowed")

    def review(self, command, **options):
        return review_pointer([update(command=command)], **(self.context | options))

    def test_existing_validators_and_window_relative_positions(self):
        # Validate the actual internal shape with the independent portable validator.
        original = self.anchors.reference

        def check(state, step):
            validate(step)
            return original(state, step)

        with patch.object(self.anchors, "reference", side_effect=check):
            for source, expected in ((MOVE, "move"), (dict(MOVE, type="click", button="left"), "click"),
                                     (dict(MOVE, type="click", button="right"), "right")):
                self.assertEqual(self.review(source), Review(expected, (71, 85)))
            self.assertEqual(self.review(DRAG), Review("drag", (71, 85), (319, 133)))
            scroll = dict(MOVE, type="scroll", dx=0, dy=24)
            self.assertEqual(self.review(scroll, units_per_up=-2), Review("wheel", (71, 85), ticks=-12))
            self.assertEqual(self.review(scroll, units_per_up=12).ticks, 2)

    def test_full_update_and_terminal_guards(self):
        begin, delta, ready = update("begin"), update("delta"), update(command=MOVE)
        result = review_pointer([begin, delta, ready], **self.context)
        self.assertEqual(result, Review("move", (71, 85)))
        self.assertNotIn(self.context["anchor"], repr(result))
        for seq in ([], [begin], [delta, ready], [ready, ready], [begin, ready, update("cancelled")],
                    [begin, update("cancelled"), ready], [begin, dict(ready, command_id="different")],
                    [dict(ready, input_video_capture_ntp_ms=STAMP-1)], [dict(begin, command=MOVE), ready],
                    [dict(ready, append="discard")], [begin] + [delta]*63 + [ready], [None]):
            with self.subTest(sequence=len(seq)), self.assertRaises(ValueError):
                review_pointer(seq, **self.context)

    def test_no_implicit_coordinates_or_permissions(self):
        for opts in (dict(coordinates="screen"), dict(coordinates=None), dict(capture_ms=True),
                     dict(capture_ms=STAMP+1), dict(anchor="0"*16), dict(anchors=Anchors()),
                     dict(state=dict(self.state, generation=4)), dict(state=dict(self.state, foreground=False)),
                     dict(state=dict(self.state, window="2.3")), dict(state=dict(self.state, bounds=[0]*4))):
            with self.subTest(keys=tuple(opts)), self.assertRaises(ValueError):
                self.review(MOVE, **opts)
        for outcome in ("blocked", "cancelled", "unavailable", None, True, "unknown"):
            with self.subTest(outcome=outcome), self.assertRaises(ValueError):
                self.review(MOVE, safety_outcome=outcome)

    def test_no_lossy_scroll_conversion(self):
        scroll = dict(MOVE, type="scroll", dx=0, dy=120)
        for units in (None, False, 0, 7, 1, 120.0):
            with self.subTest(units=units), self.assertRaises(ValueError):
                self.review(scroll, units_per_up=units)
        for cmd in (dict(scroll, dx=1), dict(scroll, dy=0), dict(scroll, dx=False), dict(scroll, dy=True)):
            with self.assertRaises(ValueError):
                self.review(cmd, units_per_up=1)

    def test_malformed_and_unsupported_commands(self):
        for cmd in (None, {}, dict(MOVE, x=-1), dict(MOVE, x=192), dict(MOVE, y=96),
                    dict(MOVE, y=True), dict(MOVE, x=1.5), dict(MOVE, relative=False),
                    dict(MOVE, type="click"), dict(MOVE, type="click", button="middle"),
                    dict(DRAG, to=DRAG["from"]), dict(DRAG, to=dict(x=192, y=0)),
                    dict(DRAG, to=[40, 50]), {"type": "text", "text": "never-echo"},
                    {"type": "confirm"}, {"type": "stop"}, {"type": "hotkey"}):
            with self.subTest(command=cmd), self.assertRaises(ValueError) as err:
                self.review(cmd)
            self.assertNotIn("never-echo", str(err.exception))

    def test_changed_dropped_replaced_and_expired_images(self):
        with self.assertRaises(ChangedTarget):
            self.review(DRAG, current_jpeg=fixture(shift=5))
        self.anchors.preview(self.state, self.region, self.image)
        with self.assertRaises(ValueError):
            self.review(MOVE)
        self.anchors.last_preview.expires = 0
        with self.assertRaises(ValueError):
            self.review(MOVE, anchor=self.anchors.last_preview.token)
        blank = fixture(blank=True)
        info = self.anchors.preview(self.state, self.region, blank)
        with self.assertRaises(MissingTarget):
            self.review(MOVE, current_jpeg=blank, anchor=info["anchor"])


if __name__ == "__main__":
    unittest.main()
