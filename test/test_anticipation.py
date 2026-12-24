"""Replay local direction votes against a newer, independently measured position."""
from pathlib import Path
import sys
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.control import anticipated_keys
from skydive_pipeline.steering import VisualServo


class AnticipationTests(unittest.TestCase):
    def setUp(self):
        self.controls = {"negative": "left", "positive": "right"}
        self.branches = {"negative": ("left",), "positive": ("right",)}
        self.before = (17, 81, -1)
        self.after = (17, 81, 1)

    def test_no_model_approval_no_keys(self):
        for current in (self.before, self.after):
            with self.subTest(current=current):
                self.assertEqual(anticipated_keys((), self.branches, self.before, current,
                                                  self.controls), ())

    def test_both_polarities_use_the_provided_mapping(self):
        for negative, positive in (("left", "right"), ("right", "left"), ("x", "q")):
            controls = {"negative": negative, "positive": positive}
            branches = {side: (key,) for side, key in controls.items()}
            for old, new, old_key, new_key in (
                    (self.before, self.after, negative, positive),
                    (self.after, self.before, positive, negative)):
                with self.subTest(old=old, mapping=controls):
                    # The original vote remains valid without alternatives in the same position.
                    self.assertEqual(anticipated_keys((old_key,), {}, old, old, controls), (old_key,))
                    self.assertEqual(anticipated_keys((old_key,), branches, old, new, controls), (new_key,))

    def test_unknown_and_neutral_positions_stop(self):
        for position in (None, (17, 81, 0)):
            for old, new in ((position, self.after), (self.before, position), (position, position)):
                with self.subTest(old=old, new=new):
                    self.assertEqual(anticipated_keys(("left",), self.branches, old, new,
                                                      self.controls), ())

    def test_marker_and_target_identity_must_both_match(self):
        for marker, target in ((25, 81), (17, 99), (25, 99), (81, 17)):
            for sign in (-1, 1):
                current = marker, target, sign
                with self.subTest(current=current):
                    self.assertEqual(anticipated_keys(("left",), self.branches, self.before,
                                                      current, self.controls), ())

    def test_changed_direction_needs_unambiguous_alternative(self):
        for branches in ({}, {"negative": ("left",)}, {"positive": ()},
                         {"positive": ("left",)}, {"positive": ("left", "right")},
                         {"positive": ("q",)}, {"positive": ("right", "q")}):
            with self.subTest(branches=branches):
                self.assertEqual(anticipated_keys(("left",), branches, self.before,
                                                  self.after, self.controls), ())

    def test_original_vote_must_match_source_direction(self):
        for approval in (("right",), ("left", "right")):
            for current in (self.before, self.after):
                with self.subTest(approval=approval, current=current):
                    self.assertEqual(anticipated_keys(approval, self.branches, self.before,
                                                      current, self.controls), ())

    def test_multiple_extra_actions_cannot_expand_on_reversal(self):
        approved = ("u", "left", "space")
        controls = dict(self.controls, approach="u", separate="d")
        votes = {"positive": ("space", "right", "u")}
        out = anticipated_keys(approved, votes, self.before, self.after, controls)
        self.assertIsInstance(out, tuple)
        self.assertCountEqual(out, ("u", "right", "space"))
        for reduced in (("right",), ("u", "right"), ("space", "right")):
            with self.subTest(reduced=reduced):
                self.assertEqual(anticipated_keys(approved, {"positive": reduced}, self.before,
                                                  self.after, controls), ())
        # A configured key is still unavailable when it was not originally approved.
        for extra in ("d", "m"):
            with self.subTest(extra=extra):
                extended = {"positive": ("right", "space", "u", extra)}
                self.assertEqual(anticipated_keys(approved, extended, self.before,
                                                  self.after, controls), ())

    def test_relation_changes_sign_in_a_continuous_image_stream(self):
        size = (420, 280)
        profile = {"origin": [500, 500], "axis": "horizontal", "negative": "x", "positive": "q"}
        controller = VisualServo(size, profile, {"x", "q"})
        relations = []
        for i in range(41):
            image = Image.new("RGBA", size, "#f7e9e3")
            draw = ImageDraw.Draw(image)
            draw.ellipse((197, 127, 223, 153), fill="#143a44")
            x = 110 + 5*i
            draw.rectangle((x-12, 72, x+12, 96), fill="#801377")
            t = i/30
            controller.observe(bytearray(image.tobytes("raw", "BGRA")), t)
            controller.act(("x", "q"), t)
            relations.append(controller.relation())
        before, after = relations[10], relations[36]
        self.assertIsNotNone(before)
        self.assertIsNotNone(after)
        self.assertEqual(before[:2], after[:2])
        self.assertEqual((before[2], after[2]), (-1, 1))
        self.assertEqual(anticipated_keys(("x",), {"positive": ("q",)}, before, after,
                                          profile), ("q",))
        controller.release()


if __name__ == "__main__":
    unittest.main()
