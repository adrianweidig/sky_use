"""Replay delayed decisions across a hidden marker or a gap in the image source."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
with patch.object(sys, "path", [str(HERE), *sys.path]):
    from test_control_labels import REQUEST, SyntheticWindow
from skydive_pipeline import control, steering
from skydive_pipeline.motion import Track


class Timeline(SyntheticWindow):
    """Advance the clock only at a read. No wall-clock delays or background work."""

    def __init__(self, *, gap, scan_first):
        super().__init__()
        self.ms = 0
        self.ticks = iter((10, 50, 270, 330, 350, 380, 450))
        self.gap = gap
        self.scan_ms, self.vote_ms = (350, 380) if scan_first else (380, 350)
        self.captures = {}
        self.scans = []
        self.presses = []

    @staticmethod
    def holdcodes(keys):
        return [{"left": 37, "right": 39, "a": 65, "d": 68}[k] for k in keys]

    @staticmethod
    def tracks(pixels, at):
        # A single neutral marker, independent of any UI or target application.
        if not pixels[0]:
            return []
        return [Track(1, at, (16, 12, 5, 5, 20, 120, 210, 25, 0, .1, .1, 80, 1, 0))]

    def initial_scan(self, monitor):
        # Keep the actual LabelMonitor and its scanning and gating logic. Schedule
        # subsequent scans on this timeline instead of starting the OCR thread.
        self.monitor = monitor
        monitor.scan()

    def native(self, cmd, **args):
        if cmd == "ocr":
            self.scans.append(self.ms)
            return {"targets": []}
        if cmd == "chord" and args["codes"]:
            self.presses.append((self.ms, args["codes"]))
        return super().native(cmd, **args)

    def offer(self, source, at, state):
        self.captures[self.ms] = (at, source.frame, state["marker_visible"])

    def deliver(self, origin_ms, choice):
        at, frame, _ = self.captures[origin_ms]
        scores = dict(A0=.01, A1=.01, WAIT=.01, STOP=.01)
        scores[choice] = .97
        answer = dict(choice=choice, confidence=.97, probabilities=scores)
        self.model.result = (at, frame, answer, self.ms - origin_ms)

    def read(self, generation, previous, x, y, w, h, dw, dh, pixels, length, age):
        self.ms = next(self.ticks)
        hidden = self.ms in (50, 270)
        if self.ms == 450 or (self.gap and hidden):
            return 0  # RegionStream.next() reports no new frame.
        self.frame = previous + 1
        pixels[0] = int(not hidden)
        if self.ms == 330:
            self.deliver(10, "A0")  # Still within TTL, but from before the break.
        if self.ms == self.scan_ms:
            self.monitor.scan()
        if self.ms == self.vote_ms:
            self.deliver(330, "A1")
        return self.frame


class ReappearanceTests(unittest.TestCase):
    def replay(self, *, gap=False, scan_first=True):
        window = Timeline(gap=gap, scan_first=scan_first)
        # Separate the synthetic marker axis from the two model-action keys.
        # A visible marker passes these keys through the real VisualServo.plan.
        request = dict(REQUEST, duration_ms=420, max_age_ms=1000,
                       allowed=["a", "d", "left", "right"],
                       tracking=dict(axis="horizontal", origin=[500, 500],
                                     negative="a", positive="d"))
        with patch("skydive_pipeline.native.Native") as native, \
                patch.object(control, "clock", lambda: window.ms / 1000), \
                patch.object(control, "Decisions", return_value=window.model), \
                patch.object(control.LabelMonitor, "start", lambda m: window.initial_scan(m)), \
                patch.object(steering, "Tracker") as tracker:
            native.return_value.context.return_value = {"app": "example.exe"}
            tracker.return_value.update.side_effect = window.tracks
            result = control.run_control(window, request)

        self.assertEqual([ms for ms, (_, _, visible) in window.captures.items() if visible],
                         [10, 330, 350, 380])
        self.assertEqual([ms for ms, (_, _, visible) in window.captures.items() if not visible],
                         [] if gap else [50, 270])
        self.assertEqual(window.scans, [10, window.scan_ms])
        self.assertEqual(result["model_choices"], {"A0": 1, "A1": 1})
        # No stale left press, even after OCR. No fresh right press until OCR.
        self.assertEqual(window.presses, [(380, [39])])
        self.assertEqual(result["applied"], 1)
        self.assertEqual(result["ocr"]["reacquisitions"], 1)
        self.assertEqual(window.calls[-1], "disarm")

    def test_old_answer_stays_blocked_after_new_text_scan(self):
        self.replay(scan_first=True)

    def test_fresh_answer_waits_for_new_text_scan(self):
        self.replay(scan_first=False)

    def test_no_intervening_frames_also_invalidates_old_answer(self):
        self.replay(gap=True)


if __name__ == "__main__":
    unittest.main()
