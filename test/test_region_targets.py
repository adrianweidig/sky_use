"""UI Automation region checks against synthetic, deliberately unfiltered window data."""
import ctypes
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
    from test_adapters import DesktopBoundary, SCRIPTS, load

ROI = [3740, 70, 95, 80]
BUTTON = [3753, 78, 60, 60]
LABEL = "Schließen"


def button(box, label=LABEL):
    return {"role": "button", "label": label, "box": box}


class RegionTargets(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", [str(SCRIPTS), *sys.path]))
        with patch.object(ctypes, "WinDLL", create=True, side_effect=lambda *a, **kw: Mock()):
            self.engine = load("region_engine", SCRIPTS / "engine.py")
        # Keep the real Python native wrapper. Stub the DLL below it so both
        # inspect and locate must cope with duplicates and out-of-region data.
        native = self.engine.native
        self.desktop = DesktopBoundary(self.engine)
        self.engine.native = native
        self.engine.dll.sky_call.side_effect = self.reply
        self.targets = []
        self.read_regions = []
        self.step = dict(action="click", via="uia", target=LABEL, region=ROI)

    def reply(self, raw):
        request = json.loads(raw)
        cmd = request.pop("cmd")
        if cmd == "controls":
            self.read_regions.append(request.get("region"))
            return json.dumps({"targets": self.targets})
        if cmd in ("ocr", "vision"):
            raise AssertionError("Explicit UIA selection must not switch to a different source")
        result = self.desktop.native(cmd, **request)
        if cmd == "stats":
            result["bounds"] = [0, 0, 3840, 2088]
        return json.dumps(result)

    def inspect(self):
        found = self.engine.request(dict(op="inspect", region=ROI))
        self.assertEqual(found["count"], len(found["targets"]))
        self.assertFalse(self.desktop.input)
        return found["targets"]

    def assert_click(self, point):
        located, metadata = self.engine.locate(self.step)
        self.assertEqual(metadata["source"], "uia")
        self.assertEqual(tuple(located), point)
        self.assertFalse(self.desktop.input)
        result = self.engine.run([self.step], apply=True)
        self.assertNotIn("error", result)
        self.assertEqual(result["steps"][0]["point"], list(point))
        self.assertEqual(self.desktop.input, [
            ("send", dict(kind="click", x=point[0], y=point[1], ticks=0))])
        self.assertGreaterEqual(len(self.read_regions), 3)
        self.assertTrue(all(region == ROI for region in self.read_regions))

    def assert_blocked(self):
        result = self.engine.run([self.step], apply=True)
        self.assertIn("error", result)
        self.assertTrue(result["stopped"])
        self.assertEqual(result["steps"], [])
        self.assertFalse(self.desktop.input)
        self.assertEqual(self.desktop.calls[-1], "disarm")

    def test_exact_hits_survive_both_reader_and_client_result_limits(self):
        from skytools import inspect_targets
        self.targets = [button([i*27, 170, 24, 20], f"Open item {i}") for i in range(72)]
        self.targets.extend([button([42, 75, 120, 20], "Open"), button([180, 75, 120, 20], "OPEN")])
        bridge = Mock()
        bridge.client.side_effect = lambda _, req: self.engine.request(req, observer=True)
        result = inspect_targets(bridge, "synthetic", dict(match="Open"))
        self.assertEqual((result["count"], result["exact_matches"]), (74, 2))
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["targets"]), 16)
        self.assertEqual([x["label"] for x in result["targets"][:3]], ["Open", "OPEN", "Open item 0"])
        self.assertFalse(self.desktop.input)

    def test_duplicates_and_outside_buttons_yield_one_window_relative_click(self):
        self.targets = [button([3771, 0, 69, 48], "Close"), button([80, 20, 48, 30], " SCHLIESSEN "),
                        button(BUTTON), button(BUTTON), button([3754, 79, 60, 60], "  SCHLIESSEN  ")]
        target, = self.inspect()
        self.assertEqual(target["role"], "button")
        self.assertEqual(target["label"].strip().casefold(), LABEL.casefold())
        self.assertIn(target["box"], [BUTTON, [3754, 79, 60, 60]])
        x, y, w, h = target["box"]
        self.assert_click((x + w // 2, y + h // 2))

    def test_two_distinct_buttons_stay_visible_and_neither_receives_input(self):
        second = [3816, 82, 16, 24]
        self.targets = [button(BUTTON), button(BUTTON), button(second, " SCHLIESSEN ")]
        self.assertCountEqual([item["box"] for item in self.inspect()], [BUTTON, second])
        self.assert_blocked()

    def test_empty_or_entirely_outside_results_never_fall_back_to_a_click(self):
        for targets in ([], [button([3771, 0, 69, 48])]):
            with self.subTest(targets=targets):
                self.targets = targets
                self.assertEqual(self.inspect(), [])
                self.assert_blocked()

    def test_center_includes_last_pixel_but_excludes_right_and_bottom_boundaries(self):
        last = [3829, 144, 10, 10]  # Center (3834,149), partially outside.
        self.targets = [button([3830, 90, 10, 10]), button([3760, 145, 10, 10]), button(last)]
        self.assertEqual([item["box"] for item in self.inspect()], [last])
        self.assert_click((3834, 149))

    def test_outside_duplicate_cannot_hide_the_first_pixel_inside(self):
        first = [3735, 65, 10, 10]
        self.targets = [button([3734, 65, 10, 10]), button(first)]
        self.assertEqual([item["box"] for item in self.inspect()], [first])
        self.assert_click((3740, 70))

    def test_pipeline_and_direct_search_share_hit_semantics(self):
        from skydive_pipeline.observer import Observer
        self.targets = [button(BUTTON), button([3754, 79, 60, 60]), button([42, 42, 40, 40])]
        candidate, = self.inspect()
        observer = Observer(Mock(call=self.engine.native))
        target, = observer.elements("controls", ROI)
        self.assertEqual(list(target.box), candidate["box"])
        self.assertEqual(target.label, candidate["label"])

    def test_partial_uia_does_not_authorize_an_input_and_auto_search_uses_ocr(self):
        from skydive_pipeline.observer import Observer
        def partial(raw):
            cmd = json.loads(raw)["cmd"]
            if cmd == "controls":
                return json.dumps({"targets": [button(BUTTON)], "incomplete": True})
            if cmd == "ocr":
                return json.dumps({"targets": [button(BUTTON)], "frame": 9})
            return self.reply(raw)
        self.engine.dll.sky_call.side_effect = partial
        with self.assertRaisesRegex(RuntimeError, "unvollständig"):
            self.inspect()
        self.assert_blocked()
        with self.assertRaisesRegex(RuntimeError, "unvollständig"):
            Observer(Mock(call=self.engine.native)).elements("controls", ROI)
        result = self.engine.locate(dict(self.step, via="auto"))
        self.assertEqual(result[1]["source"], "ocr")
        self.assertFalse(self.desktop.input)


if __name__ == "__main__":
    unittest.main()
