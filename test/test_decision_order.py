"""Offline concurrency checks for live decisions. Only the classifier is replaced."""
from io import BytesIO
from pathlib import Path
import sys
from threading import Event, Lock
from time import perf_counter
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.config import Settings
from skydive_pipeline.control import Decisions
from skydive_pipeline.inference import ConcurrencyWindow
from skydive_pipeline.task import Task


class ConcurrencyWindowTests(unittest.TestCase):
    def test_limit_is_reached_only_on_sustained_fast_replies(self):
        state=ConcurrencyWindow(16,750)
        self.assertEqual(state.limit,1)
        for frame in range(1,151):state.feedback(frame,frame,185)
        self.assertEqual((state.limit,state.increases,state.reductions),(16,15,0))
        state.feedback(151,166,2000)
        self.assertEqual((state.limit,state.reductions),(6,1))
        for n in range(152,167):state.feedback(n,166,2000)
        self.assertEqual((state.limit,state.reductions),(6,1))
        state.feedback(167,167,20000)
        self.assertEqual(state.limit,1)
        for n in range(168,175):state.feedback(n,n,50)
        self.assertEqual(state.limit,1)
        for n in range(175,178):state.feedback(n,n,50)
        self.assertEqual(state.limit,2)

    def test_disabled_pacing_does_not_change_requested_cap(self):
        state=ConcurrencyWindow(8)
        state.feedback(1,1,4000)
        self.assertEqual(state.limit,8)
        for value in (True,49,3001,700.5):
            with self.assertRaises(ValueError):ConcurrencyWindow(8,value)


class DecisionOrderTests(unittest.TestCase):
    def setUp(self):
        self.task = Task("Choose a visible control", Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")))
        self.options = {"A0": "First control", "A1": "Second control"}
        self.valid = Event()
        self.valid.set()
        self.started = {n: Event() for n in range(1, 17)}
        self.release = {n: Event() for n in self.started}
        self.finished = {n: Event() for n in self.started}
        self.failures = set()
        self.stops = set()
        self.calls = []
        self.timed_out = []
        self.active = self.peak = 0
        self.lock = Lock()
        classifier = patch("skydive_pipeline.control.classify", new=self.classify)
        classifier.start()
        self.addCleanup(classifier.stop)
        self.pool = Decisions(self.task, self.options, lambda: self.valid.is_set(),
                              remote=False, parallel=2, stagger_ms=0)
        self.closed = False
        self.addCleanup(self.shutdown)

    def shutdown(self):
        for gate in self.release.values():
            gate.set()
        if not self.closed:
            self.pool.close()
        self.assertFalse(self.timed_out, "A classifier was blocked past the test deadline")

    def classify(self, task, options, jpeg, context):
        frame = context["serial"]
        with Image.open(BytesIO(jpeg)) as image:
            level = image.getpixel((0, 0))[0]
        with self.lock:
            self.calls.append((frame, level))
            self.active += 1
            self.peak = max(self.peak, self.active)
        self.started[frame].set()
        try:
            if not self.release[frame].wait(5):
                self.timed_out.append(frame)
                raise TimeoutError("Test classifier gate never opened")
            if frame in self.failures:
                raise RuntimeError("Simulated unavailable model")
            choice = "STOP" if frame in self.stops else "A0" if frame % 2 else "A1"
            scores = {"A0": .03, "A1": .03, "WAIT": .01, "STOP": .01}
            scores[choice] = .95
            return {"choice": choice, "confidence": .95, "probabilities": scores}
        finally:
            with self.lock:
                self.active -= 1
            self.finished[frame].set()

    def offer(self, frame):
        pixels = bytearray((frame * 12,) * 3 + (255,)) * (16 * 16)
        source = SimpleNamespace(size=(16, 16), pixels=pixels, frame=frame)
        at = perf_counter()
        self.pool.offer(source, at, {"serial": frame})
        return at

    def start_call(self, frame):
        at = self.offer(frame)
        self.assertTrue(self.started[frame].wait(2), f"Frame {frame} did not reach classifier")
        return at

    def complete(self, frame):
        self.release[frame].set()
        self.assertTrue(self.finished[frame].wait(2))

    def wait_until(self, predicate):
        deadline = perf_counter() + 2
        tick = Event()
        while not predicate():
            self.assertLess(perf_counter(), deadline, "Expected worker outcome did not arrive")
            tick.wait(.002)

    def check_stable(self, expected, frames):
        # A classifier can signal completion just before the worker publishes its outcome.
        # Allow that handoff and any incorrectly queued work to become observable.
        deadline = perf_counter() + .10
        tick = Event()
        while True:
            self.assertIsNone(self.pool.error)
            self.assertEqual(self.pool.result, expected)
            with self.lock:
                self.assertEqual(self.calls, [(n, n * 12) for n in frames])
            if perf_counter() >= deadline:
                return
            tick.wait(.005)

    def newer_first(self):
        self.start_call(1)
        newer_at = self.start_call(2)
        self.complete(2)
        self.wait_until(lambda: self.pool.result is not None)
        at, frame, answer, elapsed = self.pool.result
        self.assertEqual((at, frame, answer["choice"]), (newer_at, 2, "A1"))
        self.assertGreaterEqual(elapsed, 0)
        self.complete(1)
        self.check_stable((at, frame, answer, elapsed), [1, 2])

    def test_late_answer_cannot_replace_newer_decision(self):
        self.newer_first()

    def test_late_error_cannot_invalidate_newer_decision(self):
        self.failures.add(1)
        self.newer_first()

    def test_current_error_is_still_reported(self):
        self.failures.add(1)
        self.start_call(1)
        self.complete(1)
        self.wait_until(lambda: bool(self.pool.error))
        self.assertIsNone(self.pool.result)

    def test_acknowledged_stop_remains_pending_when_another_result_completes(self):
        self.stops.add(1)
        self.start_call(1)
        self.start_call(2)
        self.complete(1)
        self.wait_until(lambda: self.pool.stopped)
        latest=self.pool.result
        self.assertEqual(latest[2]["choice"],"STOP")
        self.complete(2)
        self.offer(3)
        self.check_stable(latest,[1,2])

    def test_two_in_flight_drop_overflow_and_accept_a_fresh_frame(self):
        self.start_call(1)
        self.start_call(2)
        for frame in range(3, 16):
            self.offer(frame)
        self.complete(2)
        self.wait_until(lambda: self.pool.result is not None)
        latest = self.pool.result
        self.assertEqual(latest[1], 2)
        self.complete(1)
        self.check_stable(latest, [1, 2])
        self.assertEqual(self.peak, 2)
        self.start_call(16)
        self.complete(16)
        self.wait_until(lambda: self.pool.result[1] == 16)
        self.assertEqual(self.calls, [(1, 12), (2, 24), (16, 192)])

    def test_close_discards_pending_results_and_future_offers(self):
        self.start_call(1)
        self.start_call(2)
        self.pool.close()
        self.closed = True
        self.complete(2)
        self.complete(1)
        self.offer(3)
        self.check_stable(None, [1, 2])

    def test_invalid_source_discards_pending_result_and_future_offers(self):
        self.start_call(1)
        self.valid.clear()
        self.offer(2)
        self.complete(1)
        self.check_stable(None, [1])

    def configure(self, parallel, *, stagger_ms=0, remote=False):
        self.pool.close()
        self.pool = Decisions(self.task, self.options, self.valid.is_set,
                              remote=remote, parallel=parallel, stagger_ms=stagger_ms)

    def exercise_parallel(self, count):
        self.configure(count)
        frames = list(range(1, count + 1))
        # Block each classifier until all lanes are demonstrably in use.
        for frame in frames:
            newest_at = self.start_call(frame)
        self.assertEqual((self.active, self.peak), (count, count))
        self.complete(count)
        self.wait_until(lambda: self.pool.result is not None)
        latest = self.pool.result
        self.assertEqual(latest[:2], (newest_at, count))
        self.assertEqual(latest[2]["choice"], "A1")
        for frame in reversed(frames[:-1]):
            self.complete(frame)
        self.wait_until(lambda: self.pool.report()["older_discarded"] == count - 1)
        self.check_stable(latest, frames)
        self.assertEqual(self.task.describe()["model_calls"], count)
        self.assertEqual(self.pool.report()["max_active"], self.peak)

    def test_eight_parallel_requests(self):
        self.exercise_parallel(8)

    def test_sixteen_parallel_requests(self):
        self.exercise_parallel(16)

    def test_stagger_drops_early_frame_and_allows_next_while_busy(self):
        self.configure(2, stagger_ms=300)
        first = self.offer(1)
        self.offer(2)
        self.assertTrue(self.started[1].wait(2))
        self.assertFalse(self.started[2].wait(max(0, first + .20 - perf_counter())))
        self.offer(3)
        # Early frames must not be queued for automatic delivery at the deadline.
        self.assertFalse(self.started[3].wait(max(0, first + .33 - perf_counter())))
        fourth = self.start_call(4)
        self.assertGreaterEqual(fourth - first, .30)
        self.assertEqual(self.peak, 2)
        self.complete(4)
        self.wait_until(lambda: self.pool.result is not None)
        latest = self.pool.result
        self.assertEqual(latest[:2], (fourth, 4))
        self.complete(1)
        self.check_stable(latest, [1, 4])

    def test_remote_is_limited_to_one_request(self):
        for count in (2, 8, 16):
            with self.subTest(parallel=count), self.assertRaises(ValueError):
                rejected = Decisions(self.task, self.options, self.valid.is_set,
                                     remote=True, parallel=count)
                rejected.close()
        self.configure(1, remote=True)
        self.start_call(1)
        self.offer(2)
        self.complete(1)
        self.wait_until(lambda: self.pool.result is not None)
        latest = self.pool.result
        self.assertEqual(latest[1], 1)
        self.check_stable(latest, [1])
        self.assertEqual(self.peak, 1)


if __name__ == "__main__":
    unittest.main()
