"""Synthetic verification receipts through both workers, without a desktop or OCR engine."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "test"), str(ROOT / "scripts")]
from test_transfer import engine_fixture
from portable_stream import Feed, Window
from skyportable import Desktop
from skydive_pipeline.task import Task


def row(label="Ready", x=1, **fields):
    return dict(label=label, role="text", box=[x, 1, 7, 7], **fields)


class TaskReceipts(unittest.TestCase):
    def test_only_a_consistent_proof_can_retire_the_task(self):
        task = Task("Check the panel", None, success_label="Ready")
        proof = dict(source="ocr", matched=True, matches=1, frame=4, status="verified")
        for changes, other in ((dict(status="uncertain"), {}), (dict(status="not_observed"), {}),
                               (dict(status=None), {}), (dict(matched=False), {}), (dict(matches=2), {}),
                               (dict(matches=True), {}), (dict(reason="low_confidence"), {}),
                               (dict(incomplete=True), {}), (dict(frame=True), {}), (dict(frame=0), {}),
                               ({}, dict(timed_out=True)), ({}, dict(stopped=True)),
                               ({}, dict(feedback=dict(state="timeout"))),
                               ({}, dict(feedback=dict(state="matched", after_frame=4))),
                               ({}, dict(stream=dict(frames=3)))):
            with self.subTest(changes=changes, other=other):
                result = task.receipt(dict(verification=dict(proof, **changes), stop="goal", **other))
                self.assertNotIn("goal_reached", result)
                self.assertFalse(task.completed)
        self.assertTrue(task.receipt(dict(verification=proof))["goal_reached"])

    def test_separate_control_loop_goal_still_completes(self):
        task = Task("Check the panel", None, success_label="Ready")
        self.assertTrue(task.receipt(dict(stop="goal"))["goal_reached"])


class GoalEvidence(unittest.TestCase):
    def setUp(self):
        with patch("skydive_pipeline.motion.library", return_value=Mock()):
            w = self.win = engine_fixture()
        self.stats = dict(window="17.21", generation=4, frames=2, bounds=[0, 0, 20, 20], foreground=False)
        self.controls = Mock(return_value=dict(targets=[]))
        self.ocr = Mock(return_value=dict(targets=[row()], frame=2))

        def native(cmd, **kwargs):
            if cmd == "stats":
                return self.stats.copy()
            if cmd == "forget":
                return {}
            return {"controls": self.controls, "ocr": self.ocr}[cmd](**kwargs)

        w.native = native
        p = self.portable = self.enterContext(Desktop())
        p.acquire("observe")
        p.token, p.generation = "ab" * 12, 4
        p.window = Window(17, 21, "Widget", "Panel", (0, 0, 20, 20))
        p.dll = Feed(p.generation, p.window.bounds[2:])
        p.dll.push(bytes(1600))
        p.dll.push(bytes(1600))
        p.guard, p.lookup = Mock(cursor=None), Mock()
        p.driver = Mock(input=True, read_only=False)
        p.driver.name = "fixture"
        p.driver.current.return_value = p.window
        p.driver.foreground.return_value = 1
        p.lookup.scan.return_value = ([row(confidence=90)], p.dll.read())
        for worker in (w, p):
            worker.task = Task("Check the neutral panel", None, success_label="Ready")

    def observe(self, worker, **extra):
        opts = dict(verify_goal=True, after_frame=1, timeout_ms=0)
        opts.update(extra)
        if worker is self.win:
            return worker.request(dict(op="observe", **opts), observer=True)
        return worker.invoke("skyuse_observe", dict(session=worker.token, **opts))

    def check(self, worker, status, reason=None, **extra):
        result = self.observe(worker, **extra)
        proof = result["verification"]
        self.assertEqual((proof["status"], proof.get("reason")), (status, reason))
        for flag in (proof["matched"], result.get("goal_reached", False), worker.task.completed):
            self.assertIs(flag, status == "verified")
        self.assertNotIn("Ready", str(proof))
        return proof

    def test_complete_zero_duplicate_and_unique_are_distinct(self):
        for worker in (self.win, self.portable):
            for count, state, reason in ((0, "not_observed", None), (2, "uncertain", "ambiguous"),
                                         (1, "verified", None)):
                rows = [row(" READY ", x, confidence=87) for x in (1, 10)[:count]]
                self.ocr.return_value = dict(targets=rows, frame=2)
                self.portable.lookup.scan.return_value = (rows, self.portable.dll.read())
                proof = self.check(worker, state, reason)
                self.assertEqual((proof["matches"], proof["source"], proof["frame"]), (count, "ocr", 2))

    def test_native_caps_and_incomplete_or_malformed_scans_do_not_retire_task(self):
        for source in (self.controls, self.ocr):
            for extra in (dict(incomplete=True), dict(truncated=True), dict(count=2),
                          dict(targets=[row()] + [row("Other")] * 399)):
                source.return_value = dict(frame=2, targets=[row()]) | extra
                self.check(self.win, "uncertain", "incomplete")
            source.return_value = dict(frame=2, targets=[row(), {"label": None}])
            self.check(self.win, "uncertain", "invalid_scan")
            source.return_value = dict(targets=[])

    def test_utf16_limits_apply_to_a_possible_target_only(self):
        for source, length in ((self.controls, 200), (self.ocr, 120)):
            capped = "🚀" * (length // 2)
            source.return_value = dict(targets=[row(capped)], frame=2)
            for suffix in ("", " more"):
                self.win.task.success = capped + suffix
                self.check(self.win, "uncertain", "truncated_label")
            source.return_value = dict(targets=[])
        self.win.task.success = "Ready"
        self.ocr.return_value = dict(frame=2, targets=[row("x" * 120), row()])
        self.check(self.win, "verified")

    def test_uia_preserves_wrapper_deduplication_and_associates_current_frame(self):
        self.controls.return_value = dict(targets=[row(), row(x=2), row("x" * 200)])
        proof = self.check(self.win, "verified")
        self.assertEqual((proof["frame"], proof["source"], proof["matches"]), (2, "controls", 1))
        self.ocr.assert_not_called()

    def test_explicit_background_wait_after_an_external_action(self):
        # The observer never acquired control, so task.performed stays zero.
        w = self.win
        self.ocr.return_value = dict(targets=[], frame=2)
        original = w._native_event
        waits = []

        def repaint(stats, after, timeout):
            if after == 1:
                return original(stats, after, timeout)
            waits.append(timeout)
            if timeout < 1:
                return None
            self.stats["frames"] = 3
            self.controls.return_value = dict(targets=[row()])
            return {"frame": 3, "source": "native"}

        with patch.object(w, "_native_event", side_effect=repaint):
            proof = self.check(w, "verified", timeout_ms=2700)
        self.assertEqual(len(waits), 1)
        self.assertTrue(1.0 <= waits[0] <= 2.7)
        self.assertEqual((proof["source"], proof["frame"], w.task.performed), ("controls", 3, 0))

    def test_ocr_needs_its_own_current_frame(self):
        for worker in (self.win, self.portable):
            for frame in (None, True, 2.0, 1, 3):
                self.ocr.return_value = dict(targets=[row()])
                if frame is not None:
                    self.ocr.return_value["frame"] = frame
                self.portable.lookup.scan.return_value = ([row(confidence=90)], SimpleNamespace(frame=frame))
                reason = "invalid_frame" if type(frame) is not int else "stale_frame"
                proof = self.check(worker, "uncertain", reason)
                if frame is None:
                    self.assertIsNone(proof["frame"])

    def test_portable_confidence_and_repaint(self):
        p = self.portable
        for score in (49.9, float("nan"), True, None, 101):
            p.lookup.scan.return_value = ([row(confidence=score)], p.dll.read())
            self.check(p, "uncertain", "low_confidence")
        p.driver.foreground.return_value = p.window.xid

        def scan(*_):
            frame = p.dll.read()
            if frame.frame == 2:
                p.dll.push(bytes(1600))
                return [], frame
            return [row(confidence=50)], frame

        p.lookup.scan.side_effect = scan
        self.assertEqual(self.check(p, "verified", timeout_ms=1000)["frame"], 3)

    def test_stream_change_during_lookup_invalidates_even_a_unique_hit(self):
        def replace_windows():
            self.stats["generation"] += 1
            return self.ocr.return_value

        def replace_portable(*_):
            self.portable.generation += 1
            return self.portable.lookup.scan.return_value

        self.ocr.side_effect = replace_windows
        self.portable.lookup.scan.side_effect = replace_portable
        for worker in (self.win, self.portable):
            self.check(worker, "uncertain", "stream_changed")

    def test_timeout_without_new_frame_skips_both_providers(self):
        for worker in (self.win, self.portable):
            result = self.observe(worker, after_frame=2)
            self.assertTrue(result["timed_out"])
            self.assertNotIn("verification", result)
            self.assertFalse(worker.task.completed)
        for scan in (self.controls, self.ocr, self.portable.lookup.scan):
            scan.assert_not_called()


if __name__ == "__main__":
    unittest.main()
