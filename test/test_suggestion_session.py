"""Text-only suggestions in both session workers. No display, devices or model."""
from io import BytesIO
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "test"), str(ROOT / "scripts")]
from test_transfer import engine_fixture
import skyportable
from portable_stream import Feed, Frame, Window
from skydive_pipeline.task import Task
from skydive_pipeline.text_choice import choose as actual_choice
from skydive_pipeline.transport import systemone_format


class SuggestionSession(unittest.TestCase):
    def setUp(self):
        self.choice = dict(goal="Keep my changes", labels=["Save", "Discard", "Cancel"])
        self.choose = self.enterContext(patch("skydive_pipeline.text_choice.choose"))
        self.first = dict(choice_index=0, probabilities=[.8, .1, .06, .04])
        # Keep the actual Windows frame wait and checks, including on Unix.
        with patch("skydive_pipeline.motion.library", return_value=Mock()):
            w = self.windows = engine_fixture()
        self.state = dict(window="17.21", generation=4, frames=1, bounds=[0, 0, 20, 20], foreground=False)
        self.desktop = dict(desktop="interactive")
        w.native = Mock(side_effect=lambda cmd: {"stats": self.state, "desktop": self.desktop}[cmd].copy())

        p = self.portable = self.enterContext(skyportable.Desktop())
        p.acquire("observe")
        p.token, p.generation = "ab" * 12, 4
        p.window = Window(17, 21, "Widget", "Neutral panel", (0, 0, 20, 20))
        p.dll = Feed(p.generation, p.window.bounds[2:])
        p.dll.push(bytes(20 * 20 * 4))
        p.guard, p.lookup = Mock(cursor=None), Mock()
        p.driver = Mock(input=True, read_only=False)
        p.driver.name = "fixture"
        p.driver.current.return_value = p.window
        p.driver.foreground.return_value = 1
        self.enterContext(patch.object(Frame, "crop", side_effect=AssertionError("image")))
        endpoint = SimpleNamespace(model="fixture", protocol="systemone", url="http://127.0.0.1:1", remote=False)
        settings = SimpleNamespace(decision=endpoint, decision_mode="model", min_confidence=.65, min_margin=.15)
        for worker in (w, p):
            worker.task = Task("Observe the neutral panel", settings, success_label="Save")
            worker.task.suggest = Mock(wraps=worker.task.suggest)
            worker.task.assess_text = Mock(side_effect=AssertionError("assessment"))

    def ask(self, worker, *, observer=True, **extra):
        opts = dict(suggest=self.choice, timeout_ms=0, after_frame=0)
        opts.update(extra)
        if worker is self.windows:
            return worker.request(dict(op="observe", **opts), observer=observer)
        return worker.invoke("skyuse_observe", dict(session=worker.token, **opts))

    def test_background_readers_get_only_advice_under_the_session_lock(self):
        for worker in (self.windows, self.portable):
            def choose(endpoint, goal, question, labels, *, keys, guard):
                self.assertTrue(callable(guard))
                self.assertEqual(goal, self.choice["goal"])
                self.assertTrue(worker.task.inference.locked())
                if labels[:-1] == self.choice["labels"]:
                    return self.first
                self.assertEqual(labels[:-1], ["Discard", "Cancel", "Save"])
                return dict(choice_index=2, probabilities=[0, 0, 1, 0])

            self.choose.side_effect = choose
            result = self.ask(worker)
            worker.task.suggest.assert_called_once()
            self.assertFalse(worker.task.inference.locked())
            advice = result["suggestion"]
            self.assertEqual((advice["index"], advice["reason"], advice["model_calls"]), (0, "confirmed", 2))
            self.assertTrue(advice["advisory"])
            self.assertFalse(advice["verified"])
            self.assertFalse({"assessment", "preview", "_preview_jpeg", "verification", "steps"} & result.keys())
            state = result["stream"]
            self.assertFalse(state["foreground"] or state["task"]["goal_reached"])
            self.assertEqual((state["task"]["model_calls"], state["task"]["actions"]), (2, 0))
            if worker is self.portable:
                self.assertTrue(result["read_only"])
                self.assertFalse(result["input"])
        self.assertEqual(self.portable.lookup.mock_calls, [])
        self.portable.driver.activate.assert_not_called()
        self.portable.guard.mouse.assert_not_called()
        self.portable.guard.keyboard.assert_not_called()

    def test_exact_choice_neither_calls_a_model_nor_verifies_success(self):
        for worker in (self.windows, self.portable):
            result = self.ask(worker, suggest=dict(self.choice, goal="Save"))
            self.assertEqual(result["suggestion"]["reason"], "exact")
            self.assertFalse(result["suggestion"]["verified"] or worker.task.completed)
        self.choose.assert_not_called()

    def test_timeout_never_requests_a_suggestion(self):
        for worker in (self.windows, self.portable):
            result = self.ask(worker, after_frame=1)
            self.assertTrue(result["timed_out"])
            self.assertNotIn("suggestion", result)
            worker.task.suggest.assert_not_called()

    def test_mixed_requests_fail_before_frame_access(self):
        for worker in (self.windows, self.portable):
            for extra in (dict(assess="Wait", facts="Counter 1"), dict(verify_goal=True), dict(ocr=True),
                          dict(preview=False), dict(region=[0, 0, 10, 10]), dict(access="observe")):
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    self.ask(worker, **extra)
            worker.task.suggest.assert_not_called()
        self.windows.native.assert_not_called()
        self.portable.driver.current.assert_not_called()

    def test_inactive_controller_or_portal_cannot_use_background_exception(self):
        with self.assertRaises(ValueError):
            self.ask(self.windows, observer=False)
        self.windows.task.suggest.assert_not_called()
        self.portable.access = "control"
        with self.assertRaises(ValueError):
            self.ask(self.portable)
        self.portable.access, self.portable.driver.read_only = "observe", True
        with self.assertRaises(ValueError):
            self.ask(self.portable)
        self.portable.task.suggest.assert_not_called()

    def test_guard_interrupts_a_second_request_after_manual_stop(self):
        for worker in (self.windows, self.portable):
            def interrupted(*args, **kwargs):
                if worker is self.windows:
                    worker.dll.sky_watch.return_value = 1
                else:
                    worker.dll.close("Esc")
                return self.first

            self.choose.reset_mock()
            self.choose.side_effect = interrupted
            with self.assertRaises((ValueError, RuntimeError)):
                self.ask(worker)
            worker.task.suggest.assert_called_once()
            self.choose.assert_called_once()
            self.assertFalse(worker.task.inference.locked())

    def test_stop_during_cold_schema_discovery_prevents_the_text_post(self):
        # Keep the actual transport, mock only the network boundary.
        for worker in (self.windows, self.portable):
            systemone_format.cache_clear()
            self.addCleanup(systemone_format.cache_clear)
            endpoint = worker.task.settings.decision
            endpoint.token_env, endpoint.timeout_s = None, 1
            received = []

            def schema(request, timeout):
                received.append(request.get_method())
                self.assertEqual(request.full_url, endpoint.url + "/openapi.json")
                self.assertIsNone(request.data)
                if worker is self.windows:
                    worker.dll.sky_watch.return_value = 1
                else:
                    worker.dll.close("Esc")
                return BytesIO(b'{"components":{"schemas":{"QuestionSpec":{"properties":{"choices":{}}}}}}')

            self.choose.side_effect = actual_choice
            with patch("urllib.request.build_opener") as build:
                build.return_value.open.side_effect = schema
                with self.assertRaises((ValueError, RuntimeError)):
                    self.ask(worker)
            self.assertEqual(received, ["GET"])
            self.assertFalse(worker.task.inference.locked())

    def test_stop_while_preparing_decide_sends_no_request(self):
        worker = self.windows
        endpoint = worker.task.settings.decision
        endpoint.protocol, endpoint.token_env, endpoint.timeout_s = "decide", None, 1
        self.choose.side_effect = actual_choice
        opener = Mock()

        def create_opener(*args):
            worker.dll.sky_watch.return_value = 1
            return opener

        with patch("urllib.request.build_opener", side_effect=create_opener) as factory:
            with self.assertRaisesRegex(ValueError, "Stopp"):
                self.ask(worker)
            factory.assert_called_once()
            opener.open.assert_not_called()
        self.assertFalse(worker.task.inference.locked())

    def test_changed_target_after_last_guard_discards_result(self):
        for worker in (self.windows, self.portable):
            def changed(*args, **kwargs):
                if worker is self.windows:
                    self.state["generation"] += 1
                else:
                    worker.token = "cd" * 12
                return dict(choice_index=0, probabilities=[1, 0, 0, 0])

            self.choose.side_effect = changed
            with self.assertRaises(ValueError):
                self.ask(worker)
            worker.task.suggest.assert_called_once()


if __name__ == "__main__":
    unittest.main()
