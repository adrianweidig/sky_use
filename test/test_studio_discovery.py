"""Synthetic Studio discovery events. No Tk window, worker, subprocess or socket."""
from dataclasses import replace
from pathlib import Path
import queue
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

from skydive_pipeline import studio_discovery as ui, studio_i18n as i18n
from skydive_pipeline.local_discovery import Discovery
from skydive_pipeline.studio_local_endpoint import Target, default_url

FIRST = Target("openai-compatible", default_url("vllm"), "demo/vision")
SECOND = Target("ollama", default_url("ollama"), "demo/vision")
PROTECTED = Target("vllm", FIRST.url, FIRST.model)
INFO = Discovery((FIRST, SECOND), FIRST, False, True, True, ("parakeet:v3", "whisper:small"),
                 ("Example",), {"state": "ready"})


class DiscoveryDialogTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("en")
        self.discover = self.enterContext(patch.object(ui, "discover", return_value=INFO))
        self.thread = self.enterContext(patch.object(ui.threading, "Thread"))
        self.checker = self.enterContext(patch.object(ui, "LocalModelDialog"))
        self.button = self.enterContext(patch.object(ui, "Button", side_effect=lambda _, t, label, cmd, **kw:
            Mock(text=label, command=cmd, active=kw.get("active", False))))
        self.s = SimpleNamespace(
            root=Mock(), t=Mock(), d=int, enabled=True, closing=False, job=None, _local_scan=None,
            discovered_local_target=None, discover_protected_local=Mock(return_value=PROTECTED),
            verify_protected_local=Mock(), stt=Mock(), provider=Mock(), decider=Mock(),
            install_speech=Mock(), close=Mock())
        self.s.stt.get.return_value = "whisper:small"
        self.s.stt.set.side_effect = lambda value: setattr(self.s.stt.get, "return_value", value)
        d = self.d = self.s.server_dialog = ui._Dialog.__new__(ui._Dialog)
        d.s, d._w = self.s, ".fixture"
        for field in ("list", "rescan", "empty", "detail", "address", "status", "speech", "check",
                      "grab_release", "destroy"):
            setattr(d, field, Mock())
        d.list.get_children.return_value = d.list.selection.return_value = ()
        d.list.delete.side_effect = lambda *_: setattr(d.list.selection, "return_value", ())
        d.list.selection_set.side_effect = lambda index: setattr(d.list.selection, "return_value", (index,))
        d.speech.winfo_children.return_value = ()

    def tearDown(self):
        self.s.provider.set.assert_not_called()
        self.s.decider.set.assert_not_called()

    def show(self, info=INFO, protected=None):
        state = self.s._local_scan = ui._Scan(False, info, protected)
        self.s.discovered_local_target = protected
        self.d.show_scan(state)
        return state

    def test_replacing_and_closing_a_scan_cancel_only_their_own_timer(self):
        self.s.root.after.side_effect = ("first", "second")
        previous = ui._scan(self.s)
        _, poll, *args = self.s.root.after.call_args.args
        current = ui._scan(self.s)
        self.s.root.after_cancel.assert_called_once_with("first")
        self.assertIsNone(previous.timer)
        poll(*args)
        self.assertIs(self.s._local_scan, current)
        self.assertEqual(current.timer, "second")
        ui.cancel_scan(self.s)
        ui.cancel_scan(self.s)
        self.s.root.after_cancel.assert_called_with("second")
        self.assertEqual(self.s.root.after_cancel.call_count, 2)
        self.assertIsNone(self.s._local_scan)
        self.assertIsNone(self.s.discovered_local_target)

    def test_cached_scan_never_reports_short_lived_decision_availability(self):
        summary = ui._summary(INFO)
        self.assertIn("Freefall", summary)
        self.assertEqual(summary, ui._summary(replace(INFO, decision={"state": "expired"})))
        self.assertNotIn("Decision", summary)

    def test_saved_choice_wins_over_suggestion_and_missing_target_is_never_replaced(self):
        self.s.saved_planner = SECOND
        self.s.planner_status = Mock()
        def finish(result):
            state = self.s._local_scan = ui._Scan()
            out = queue.SimpleQueue()
            out.put((result, None))
            ui._collect(self.s, state, out)
        finish(INFO)
        self.assertEqual(self.d.target, SECOND)
        self.assertFalse(self.s.planner_missing)
        finish(replace(INFO, planners=(FIRST,)))
        self.assertTrue(self.s.planner_missing)
        self.assertEqual(self.s.saved_planner, SECOND)
        self.checker.assert_not_called()
        self.s.verify_protected_local.assert_not_called()
        finish(INFO)
        self.assertFalse(self.s.planner_missing)
        self.assertEqual(self.s.planner_status.call_count, 3)
        self.s.saved_planner = replace(SECOND, url="http://127.0.0.1:8809/lab/v1")
        finish(INFO)
        self.assertFalse(self.s.planner_missing)
        self.assertEqual(self.s.planner_status.call_count, 3)

    def test_one_scan_and_main_thread_delivery_without_inference(self):
        self.assertIsNone(ui.start_scan(self.s))
        self.assertIsNone(ui.start_scan(self.s))
        self.thread.return_value.start.assert_called_once()
        worker = self.thread.call_args.kwargs
        _, poll, *args = self.s.root.after.call_args.args
        poll(*args)
        self.assertEqual(self.s.root.after.call_count, 2)
        worker["target"](*worker["args"])
        self.assertTrue(self.s._local_scan.pending)
        self.assertIsNone(self.s.discovered_local_target)
        self.d.list.insert.assert_not_called()
        poll(*args)
        self.assertIs(ui.start_scan(self.s), INFO)
        self.assertEqual(self.s.discovered_local_target, PROTECTED)
        self.assertEqual(self.d.targets, (PROTECTED, SECOND))
        self.discover.assert_called_once_with()
        self.s.discover_protected_local.assert_called_once_with()
        self.s.verify_protected_local.assert_not_called()
        self.checker.assert_not_called()
        self.s.stt.set.assert_not_called()

    def test_delayed_results_ignored_after_rescan_or_close(self):
        prior = ui._Scan()
        self.s._local_scan = ui._Scan()
        out = queue.SimpleQueue()
        out.put((INFO, PROTECTED))
        ui._collect(self.s, prior, out)
        self.s.closing = True
        ui._collect(self.s, self.s._local_scan, out)
        self.assertTrue(prior.pending and self.s._local_scan.pending)
        self.assertIsNone(self.s.discovered_local_target)
        self.s.root.after.assert_not_called()
        self.d.list.insert.assert_not_called()

    def test_failure_is_generic_and_rescan_is_explicit(self):
        out = queue.SimpleQueue()
        self.discover.side_effect = RuntimeError("internal detail")
        self.s.discover_protected_local.side_effect = ValueError("internal detail")
        ui._read(out, self.s.discover_protected_local)
        self.assertEqual(out.get_nowait(), (None, None))
        self.show(None)
        self.assertIn("Try again", self.d.status.configure.call_args.kwargs["text"])
        self.d.refresh()
        self.d.refresh()
        self.thread.return_value.start.assert_called_once()
        self.assertTrue(self.d.scan.pending)
        self.assertIsNone(self.d.target)
        self.d.check.set_enabled.assert_called_with(False)

    def test_suggestion_only_prefills_and_explicit_choice_checks_exact_target(self):
        self.show()
        self.assertTrue(callable(self.d.state))
        self.assertEqual(self.d.target, FIRST)
        self.assertNotIn("Example", self.d.status.configure.call_args.kwargs["text"])
        self.d.list.selection_set("1")
        self.d.pick()
        self.checker.assert_not_called()
        self.d.verify()
        self.checker.assert_called_once_with(self.s)
        checker = self.checker.return_value
        checker.select_server.assert_called_once_with(SECOND.server)
        checker.url.set.assert_called_once_with(SECOND.url)
        checker.model.set.assert_called_once_with(SECOND.model)
        checker.start.assert_called_once_with(True)
        self.s.verify_protected_local.assert_not_called()

    def test_ambiguous_choice_and_invalid_or_stale_scans_cannot_start(self):
        self.show(replace(INFO, recommended=None, ambiguous=True))
        self.assertIsNone(self.d.target)
        self.d.verify()
        self.show()
        for name, value in (("job", object()), ("enabled", False), ("closing", True),
                            ("_local_scan", ui._Scan()), ("discovered_local_target", PROTECTED)):
            with patch.object(self.s, name, value):
                self.d.verify()
        with patch.object(self.d.scan, "pending", True):
            self.d.verify()
        self.checker.assert_not_called()
        self.s.verify_protected_local.assert_not_called()

    def test_same_address_and_model_under_an_alias_cannot_skip_protected_check(self):
        state = self.show(protected=PROTECTED)
        self.assertEqual(self.d.targets, (PROTECTED, SECOND))
        self.assertIsNone(self.d.target)
        ui._verify(self.s, state, FIRST)
        self.d.list.selection_set("0")
        with patch.object(self.s, "verify_protected_local", None):
            self.d.pick()
            self.d.check.set_enabled.assert_called_with(False)
            self.d.verify()
        self.d.pick()
        self.d.verify()
        self.s.verify_protected_local.assert_called_once_with(PROTECTED)
        self.d.destroy.assert_called_once_with()
        self.checker.assert_not_called()

    def test_speech_selection_is_explicit_installed_only_and_keeps_focusable_buttons(self):
        save = self.enterContext(patch.object(ui.studio_choices.studio_recognizer, "save"))
        self.show()
        choices = self.d.speech_buttons
        self.assertTrue(choices["whisper:small"].active)
        self.assertEqual(choices["parakeet:v3"].text, "Parakeet V3")
        self.d.speak("whisper:turbo")
        self.d.speak("unknown")
        self.s.stt.set.assert_not_called()
        save.assert_not_called()
        choices["parakeet:v3"].command()
        save.assert_called_once_with("parakeet:v3")
        self.s.stt.set.assert_called_once_with("parakeet:v3")
        self.assertIs(self.d.speech_buttons, choices)
        self.assertTrue(choices["parakeet:v3"].active)
        self.assertFalse(choices["whisper:small"].active)
        self.s.install_speech.assert_not_called()

    def test_empty_scan_explains_next_step_without_installing(self):
        self.show(replace(INFO, planners=(), recommended=None, local_stt=False, speech_models=()))
        self.assertIn("Start your local server", self.d.empty.configure.call_args.kwargs["text"])
        self.assertEqual(self.button.call_args.args[2], "Set up local speech")
        self.d.check.set_enabled.assert_called_with(False)
        self.s.install_speech.assert_not_called()
        self.button.call_args.args[3]()
        self.s.install_speech.assert_called_once_with()
        self.assertIsNone(self.s.server_dialog)

    def test_obsolete_dialog_cannot_replace_or_close_its_successor(self):
        self.show()
        replacement = self.s.server_dialog = Mock()
        self.d.refresh()
        self.d.verify()
        self.d.speak("parakeet:v3")
        self.d.route(self.s.install_speech)
        self.d.close(shutdown=True)
        self.assertIs(self.s.server_dialog, replacement)
        self.checker.assert_not_called()
        self.thread.assert_not_called()
        self.s.close.assert_not_called()
        self.s.stt.set.assert_not_called()
        self.s.install_speech.assert_not_called()


if __name__ == "__main__":
    unittest.main()
