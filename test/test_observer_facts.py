"""Windows observation checks, with no live model, images, focus or user input."""
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_transfer import engine_fixture


class LocalAdvice(unittest.TestCase):
    def setUp(self):
        # Exercise the Windows worker on any host without loading a Windows DLL.
        with patch("skydive_pipeline.motion.library", return_value=Mock()):
            engine = self.engine = engine_fixture()
        self.state = dict(window="17.21", generation=3, bounds=[10, 20, 600, 400], foreground=False)
        self.desktop = {"desktop": "interactive"}
        self.req = dict(op="observe", facts="Counter 0131", assess="Continue observing.")
        engine.task = Mock(inference=threading.Lock(), simulation=None)
        engine.task.receipt.side_effect = lambda value: value
        engine.task.assess_text.return_value = {"advisory": True, "model_input": "text"}
        engine.observe = Mock(side_effect=lambda *args: dict(timed_out=False, stream=self.state.copy()))
        # Any attempt to retrieve an image or send input is a test failure.
        engine.native = Mock(side_effect=lambda cmd: {"stats": self.state, "desktop": self.desktop}[cmd].copy())

    def test_worker_may_allow_explicit_facts_only(self):
        response = self.engine.request(self.req, observer=True)
        guard = self.engine.task.assess_text.call_args.kwargs["guard"]
        self.assertTrue(callable(guard))
        self.engine.task.assess_text.assert_called_once_with(self.req["facts"], self.req["assess"], guard=guard)
        self.assertTrue(response["assessment"]["advisory"])
        self.assertFalse(response["stream"]["foreground"])
        self.assertNotIn("preview", response)
        with self.assertRaises(ValueError):
            self.engine.request(dict(self.req, preview=True), observer=True)
        with self.assertRaisesRegex(ValueError, "Vordergrund"):
            self.engine.request(dict(self.req, verify_goal=True), observer=True)

    def test_clients_cannot_assert_observer_access(self):
        with self.assertRaisesRegex(ValueError, "Vordergrund"):
            self.engine.request(dict(self.req, observer=True, access="observe"))
        self.engine.task.assess_text.assert_not_called()
        self.state["foreground"] = True
        self.engine.request(self.req)
        self.engine.task.assess_text.assert_called_once()

    def test_stop_lock_and_replacement_discard_inflight_advice(self):
        for field, value in (("window", "77.78"), ("generation", 9), ("bounds", [1, 2, 4, 8])):
            with self.subTest(field=field):
                self.engine.task.assess_text.side_effect = lambda *_, **kw: self.state.update({field:value})
                with self.assertRaisesRegex(ValueError, "Bildstrom"):
                    self.engine.request(self.req, observer=True)
        self.engine.task.assess_text.side_effect = lambda *_, **kw: self.desktop.update(desktop="locked")
        with self.assertRaisesRegex(ValueError, "Stopp"):
            self.engine.request(self.req, observer=True)
        self.desktop["desktop"] = "interactive"
        self.engine.dll.sky_watch.return_value = 1
        self.engine.task.assess_text.reset_mock()
        with self.assertRaisesRegex(ValueError, "Stopp"):
            self.engine.request(self.req, observer=True)
        self.engine.task.assess_text.assert_not_called()


if __name__ == "__main__":
    unittest.main()
