"""Use a disposable home, synthetic events and a real isolated stdio process."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import live_diagnostics as diag, studio_process


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(diag.live_voice, "settings_path",
                                       return_value=self.root / "voice.json"))
        self.secret = "NEVER-LOG-this-OR-send-it"
        self.args = ["live", "--stdio", "--mic", "--screen", "--personal-wake",
                     "--provider", self.secret, "--wake-word", self.secret]

    def test_response_timing_crosses_tasks_but_not_turns(self):
        from contextvars import copy_context
        from skydive_pipeline import audio_health
        events = []
        with patch.object(audio_health, "monotonic", return_value=7.0):
            for gap, expected in ((.09, "ack_within_250ms"), (.5, "ack_within_500ms"),
                                  (.6, "ack_within_1s"), (1.25, "ack_over_1s")):
                events.clear()
                with audio_health.reporting(events.append):
                    output = copy_context()
                    copy_context().run(audio_health.mark, "acoustic_match")
                    output.run(audio_health.playback_started, 7 + gap)
                    output.run(audio_health.playback_started, 9.0)
                self.assertEqual(events, ["acoustic_match", expected])
                with audio_health.reporting(events.append):
                    audio_health.playback_started(9.0)
                self.assertEqual(len(events), 2)
                self.assertIn(expected, diag._CODES)

    def test_app_lookup_failures_do_not_identify_a_target_or_persist_advice(self):
        trace = diag.Trace(self.args)
        for reason in ("window_not_found", "app_not_found", "folder_unavailable",
                       "choose_input_window", "outlook_unavailable"):
            trace.feed(json.dumps(dict(event="live", status="needs_input", reason=reason,
                                       target=self.secret)) + "\n")
        raw = diag.report()
        self.assertIn("draft_unavailable", raw)
        self.assertNotIn("outlook", raw.lower())
        self.assertNotIn(self.secret, raw)
        self.assertNotIn("unknown_reason", raw)
        hint = "local hint"
        self.assertIn(hint, diag.report(explain=lambda rows: hint if rows[-1][-1] == "draft_unavailable" else ""))
        self.assertNotIn(hint, trace.path.read_text("utf8"))
        self.assertNotIn(hint, diag.report())

    def test_fragmented_messages_private_events_and_bad_data_never_persist(self):
        trace = diag.Trace(self.args)
        path = trace.path
        self.assertIsNotNone(path)
        for item in [{"event": "heard", "text": self.secret},
                     {"event": "wake_match", "address": self.secret},
                     {"event": "live", "status": "needs_input", "mic_stage": "transcribing",
                      "reason": "full_access_required", "draft": self.secret, "advice": self.secret},
                     {"event": "live", "status": "error", "reason": self.secret, "outcome": "error"},
                     {"event": "voice_diagnostic", "code": self.secret},
                     {"event": "voice_diagnostic", "code": "output_underflow"},
                     {"status": ["exfil"], "reason": {"key": self.secret}}]:
            line = json.dumps(item) + "\n"
            for i in range(0, len(line), 7):
                trace.feed(line[i:i+7])
        trace.feed("[" * 17000 + self.secret + "\n")
        trace.feed(self.secret)
        trace.mark(self.secret)
        trace.finish(1)
        self.assertEqual(trace.pending, "")
        self.assertNotIn(self.secret, path.read_text("ascii"))
        report = diag.report()
        for word in ("personal_wake", "screen", "observe", "with_planner", "recognized",
                     "full_access_required", "output_underflow", "unknown_reason", "exit_error"):
            self.assertIn(word, report)
        self.assertNotIn("missing_result", report)
        self.assertNotIn(str(self.root), report)
        self.assertNotIn(self.secret, report)
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_uses_monotonic_time_no_negative_or_unknown_data_on_read(self):
        with patch.object(diag.time, "monotonic", side_effect=[10, 10.1, 10.2, 10.375]):
            trace = diag.Trace(self.args)
            trace.mark("listening")
            trace.mark("listening")  # repeated heartbeat is omitted
            trace.mark("speaking")
            trace.mark("output_ok")
        self.assertIn("375 ms  (+  175)", diag.report())
        self.assertEqual(diag.report().count("listening"), 1)
        path = trace.path
        for raw in ([self.secret, [[0, "listening"]]], ["1.0.0", [[0, self.secret]]],
                    ["1.0.0", [[10, "ready"], [1, "output_ok"]]], {}, [False, 1]):
            path.write_text(json.dumps(raw))
            self.assertEqual(diag.report(), "")

    def test_rolling_limit_keeps_bootstrap_and_exit(self):
        for _ in range(8):
            trace = diag.Trace(self.args)
        for _ in range(diag._TAIL + 2):
            trace.mark("wake_missed")
        path = trace.path
        trace.finish(0xC0000005)
        self.assertEqual(len(diag._files()), 6)
        self.assertLess(path.stat().st_size, diag._MAX)
        report = diag.report()
        for word in ("truncated", "exit_access_violation", "missing_result", "personal_wake"):
            self.assertIn(word, report)

    def test_disable_and_clear_also_stop_active_writer_and_preserve_unrelated_files(self):
        trace = diag.Trace(self.args)
        other = trace.path.with_name("unrelated.json")
        other.write_text(self.secret)
        self.assertTrue(diag.set_enabled(False))
        self.assertFalse(diag.enabled())
        trace.mark("output_failed")
        self.assertNotIn("output_failed", diag.report())
        self.assertIsNone(diag.Trace(self.args).path)
        self.assertTrue(diag.clear())
        self.assertFalse(diag.enabled())
        self.assertTrue(diag.set_enabled(True))
        trace = diag.Trace(self.args)
        self.assertTrue(diag.clear())
        trace.mark("listening")
        trace.finish(0)
        self.assertFalse(diag.report())
        self.assertEqual(other.read_text(), self.secret)

    def test_storage_errors_do_not_block_or_redirect_a_turn(self):
        with patch.object(diag, "_save", side_effect=PermissionError):
            trace = diag.Trace(self.args)
            trace.feed('{"event":"wake_match"}' + "\n")
            trace.finish(0)
            self.assertEqual(diag.report(), "")
        trace = diag.Trace(self.args)
        alias = self.root / "other.json"
        try:
            os.link(trace.path, alias)
        except OSError:
            self.skipTest("no hard links on this filesystem")
        self.assertFalse(diag.clear())
        self.assertFalse(diag.report())
        self.assertTrue(trace.path.exists())

    def test_read_only_command_never_launches_capture_or_uses_network(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import skyuse_companion
        trace = diag.Trace(self.args)
        trace.mark("wake_missed")
        out = StringIO()
        with patch("skyuse_profiles.core_only", return_value=False), redirect_stdout(out), \
                patch("subprocess.Popen", side_effect=AssertionError), \
                patch("socket.create_connection", side_effect=AssertionError):
            self.assertEqual(skyuse_companion.command(self.root, "diagnostics", []), 0)
        self.assertIn("wake_missed", out.getvalue())
        self.assertNotIn(self.secret, out.getvalue())

    def test_actual_runner_records_unexpected_exit_without_copying_stdout_or_stderr(self):
        source = ("import sys,json\nprint(json.dumps(dict(event='heard',text='private-sentinel')))\n"
                  "print(json.dumps(dict(event='listen',mic_stage='opening')))\n"
                  "print('private-sentinel',file=sys.stderr)\nsys.exit(29)")
        with patch.object(studio_process, "command", return_value=[
                sys.executable, "-I", "-B", "-S", "-c", source]):
            job = studio_process.Runner(["listen", "--stdio", "--mic"])
            while True:
                kind, chunk = job.events.get(timeout=10)
                if kind == "done":
                    break
        self.assertEqual(chunk, 29)
        report = diag.report()
        for word in ("voice_only", "opening", "recognized", "missing_result", "exit_error"):
            self.assertIn(word, report)
        self.assertNotIn("private-sentinel", report)
        self.assertNotIn("private-sentinel", diag._files()[0].read_text())


if __name__ == "__main__":
    unittest.main()
