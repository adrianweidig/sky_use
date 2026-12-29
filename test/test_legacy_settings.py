import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from skyuse_legacy_settings import preview_settings
finally:
    sys.path.pop(0)


class LegacySettingsTests(unittest.TestCase):
    def test_projection(self):
        expected = dict(min_confidence=0, min_margin=1, min_visual_confidence=.75,
                        delta_threshold=1, settle_timeout_s=30, max_steps=32)
        source = dict(expected, browser_url="https://example.invalid", live={},
                      decision_mode="events", decision={}, future=True)
        self.assertEqual(preview_settings(source), expected)
        self.assertIn("live", source)
        self.assertEqual(preview_settings({}), {})

    def test_invalid(self):
        for key, values in dict(min_margin=[True, -1, 1.1, float("nan"), "private"],
                                delta_threshold=[0, 2], settle_timeout_s=[0, 31, float("inf")],
                                max_steps=[False, 1.5, 0, 33]).items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError) as err:
                    preview_settings({"min_confidence": .5, key: value})
                self.assertNotIn("private", str(err.exception))
        with self.assertRaises(ValueError):
            preview_settings([])


if __name__ == "__main__":
    unittest.main()
