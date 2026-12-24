"""Short-lived target references. All window data and input delivery are simulated."""
from copy import deepcopy
import ctypes
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
    from test_adapters import DesktopBoundary, OTHER, SCRIPTS, WINDOW, load

sys.path.insert(0, str(SCRIPTS))
from skydive_pipeline import anchors

STREAM = dict(window=WINDOW, generation=4)
REGION = [20, 10, 300, 160]
BUTTON = dict(label="Öffne Auswahl", role="button", box=[40, 30, 60, 20])


class SharedAnchors(unittest.TestCase):
    def setUp(self):
        self.store = anchors.Anchors()
        self.now = self.enterContext(patch.object(anchors, "clock", return_value=100.))

    def issue(self, source="accessibility"):
        target, = self.store.issue(STREAM, [BUTTON], source, REGION)
        return dict(anchor=target["anchor"], target="  ÖFFNE   AUSWAHL  ", action="click")

    def test_normalization_and_capture_constraints_are_restored_without_mutating_the_plan(self):
        step = self.issue()
        self.assertRegex(step["anchor"], r"^[0-9a-f]{16}$")
        exact, expected = self.store.restrict(STREAM, step)
        self.assertEqual(exact, dict(step, via="accessibility", region=REGION))
        self.assertNotIn("via", step)
        self.assertNotIn("region", step)
        self.assertNotIn("anchor", BUTTON)
        anchors.check_match(expected, dict(BUTTON, box=[42, 28, 60, 20]))
        for change in (dict(role="link"), dict(box=[43, 30, 60, 20]), dict(box=[40, 30, 60, 23])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                anchors.check_match(expected, dict(BUTTON, **change))

    def test_wrong_window_generation_target_region_source_or_store_rejected(self):
        step = self.issue()
        for stream in (dict(STREAM, window=OTHER), dict(STREAM, generation=5)):
            with self.subTest(stream=stream), self.assertRaises(ValueError):
                self.store.restrict(stream, step)
        for change in (dict(target="Andere Auswahl"), dict(via="ocr"), dict(region=[20, 10, 301, 160])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.restrict(STREAM, dict(step, **change))
        with self.assertRaises(ValueError):
            anchors.Anchors().restrict(STREAM, step)

    def test_reference_expires_at_45_seconds_even_after_a_recent_lookup(self):
        step = self.issue()
        self.now.return_value = 144.999
        self.store.restrict(STREAM, step)
        self.now.return_value = 145.
        with self.assertRaises(ValueError):
            self.store.restrict(STREAM, step)

    def test_oldest_reference_evicted_when_store_is_full(self):
        steps = [self.issue() for _ in range(129)]
        self.assertEqual(len({s["anchor"] for s in steps}), 129)
        with self.assertRaises(ValueError):
            self.store.restrict(STREAM, steps[0])
        self.store.restrict(STREAM, steps[1])
        self.store.restrict(STREAM, steps[-1])


class EngineAnchors(unittest.TestCase):
    def setUp(self):
        with patch.object(ctypes, "WinDLL", create=True, side_effect=lambda *a, **k: Mock()):
            self.engine = load("anchor_engine", SCRIPTS / "engine.py")
        self.desktop = DesktopBoundary(self.engine)
        self.generation = STREAM["generation"]
        self.targets = [deepcopy(BUTTON)]
        self.reads = []
        self.on_compare = None
        self.engine.native = self.native
        self.now = self.enterContext(patch.object(anchors, "clock", return_value=100.))
        self.probe = self.enterContext(patch("skydive_pipeline.task.model_status",
                                            side_effect=AssertionError("Unexpected model probe")))
        self.connect = self.enterContext(patch("socket.create_connection",
                                              side_effect=AssertionError("Unexpected connection")))
        self.desktop.start(window=WINDOW, goal="Auswahl anzeigen")

    def tearDown(self):
        self.probe.assert_not_called()
        self.connect.assert_not_called()
        self.assertNotIn("vision", self.desktop.calls)

    def native(self, cmd, **args):
        result = self.desktop.native(cmd, **args)
        if cmd == "stats":
            result["generation"] = self.generation
        if cmd == "switch":
            self.generation += 1
        if cmd in ("controls", "ocr"):
            self.reads.append((cmd, args.get("region")))
            result["targets"] = deepcopy(self.targets)
        if cmd == "compare" and self.on_compare:
            self.on_compare()
        return result

    def inspect(self, ocr=False):
        reply = self.engine.request(dict(op="inspect", match="Auswahl", region=REGION, ocr=ocr))
        self.assertEqual(reply["count"], 1)
        target, = reply["targets"]
        self.assertEqual(target["box"], BUTTON["box"])
        self.assertFalse(self.desktop.input)
        self.reads.clear()
        return dict(action="click", target=target["label"], anchor=target["anchor"])

    def execute(self, step, apply=True):
        return self.engine.request(dict(op="run", apply=apply, plan=[step]))

    def blocked(self, step):
        result = self.execute(step)
        self.assertFalse(self.desktop.input)
        self.assertIn("error", result)
        self.assertTrue(result["stopped"])
        self.assertEqual(result["steps"], [])
        self.assertEqual(self.desktop.calls[-1], "disarm")

    def test_uia_reference_uses_fresh_geometry_and_preview_does_not_authorize_input(self):
        step = self.inspect()
        self.targets[0]["box"] = [42, 28, 60, 20]
        preview = self.execute(step, apply=False)
        self.assertEqual(preview["steps"][0]["point"], [72, 38])
        self.assertFalse(self.desktop.input)
        result = self.execute(step)
        self.assertEqual(result["steps"][0]["source"], "uia")
        self.assertTrue(self.reads and all(r == ("controls", REGION) for r in self.reads))
        self.assertEqual(self.desktop.input, [("send", dict(kind="click", x=72, y=38, ticks=0))])

    def test_ocr_reference_never_falls_back_to_uia(self):
        step = self.inspect(ocr=True)
        result = self.execute(step)
        self.assertEqual(result["steps"][0]["source"], "ocr")
        self.assertEqual(self.reads, [("ocr", REGION)])
        self.assertEqual(len(self.desktop.input), 1)

    def test_wrong_label_source_or_region_rejected_before_target_lookup(self):
        step = self.inspect()
        for change in (dict(target="Andere Auswahl"), dict(via="ocr"), dict(region=[21, 10, 300, 160])):
            with self.subTest(change=change):
                self.blocked(dict(step, **change))
        self.assertFalse(self.reads)

    def test_disappeared_renamed_moved_replaced_or_ambiguous_target_never_clicked(self):
        step = self.inspect()
        other = dict(BUTTON, box=[150, 40, 60, 20])
        for current in ([], [dict(BUTTON, label="Andere Auswahl")], [other],
                        [dict(BUTTON, role="link")], [BUTTON, other]):
            with self.subTest(current=current):
                self.targets = current
                self.blocked(step)
        self.assertTrue(self.reads and all(r == ("controls", REGION) for r in self.reads))

    def test_switch_away_and_back_between_inspect_and_run_invalidates_reference(self):
        step = self.inspect()
        for window in (OTHER, WINDOW):
            self.assertNotIn("error", self.execute(dict(action="focus", window=window)))
            self.assertEqual(self.desktop.window, window)
            self.blocked(step)
        self.assertFalse(self.reads)

    def test_expired_id_never_reverts_to_a_label_only_click(self):
        step = self.inspect()
        self.now.return_value += 45
        self.blocked(step)
        self.assertFalse(self.reads)

    def test_capture_change_between_final_comparison_and_send_blocks_the_click(self):
        step = self.inspect()
        self.on_compare = lambda: setattr(self, "generation", self.generation + 1)
        self.blocked(step)


if __name__ == "__main__":
    unittest.main()
