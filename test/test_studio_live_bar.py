"""Studio's compact view, exercised only inside a dedicated Xvfb display."""
import json
import os
from pathlib import Path
import queue
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_studio as studio
from skydive_pipeline import studio_i18n as i18n

DISPLAY = sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1"
WINDOW = {"window": "123.456", "app": "Example.exe", "bounds": [10, 10, 960, 600]}


@unittest.skipUnless(DISPLAY, "Requires the isolated Studio Xvfb fixture")
class LiveBarTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("en")
        self.root = studio.tk.Tk()
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc)
        self.job = Mock(terminal=False, stopping=False, tty=None, events=queue.SimpleQueue())
        self.job.stop.side_effect = lambda: setattr(self.job, "stopping", True)
        self.runner = Mock(return_value=self.job)
        self.s = studio.Studio(self.root, platform="win32", runner=self.runner, auto_status=False)
        self.s.ask = Mock(return_value=True)
        self.s.go("live")
        self.live = self.s.live
        self.live.bind(WINDOW, (960, 600), (120, 100, 520, 400))
        self.root.update()

    def tearDown(self):
        if self.s.job is not None:
            self.finish()
        self.root.destroy()
        self.assertFalse(self.errors, self.errors)

    def test_examples_are_drafts_and_follow_the_input_permission(self):
        live = self.live
        live.apply.set(False)
        live.example()
        self.assertEqual(live.text.get(), 'Show "Save"')
        live.apply.set(True)
        with patch.object(studio.tk.Menu, "tk_popup"):
            live.example()
            self.assertEqual(live._examples.index("end"), 3)
            live._examples.invoke(1)
            self.assertEqual(live.text.get(), "Scroll down")
            self.s.ask.return_value = False
            live.example()
            live._examples.invoke(2)
            self.assertEqual(live.text.get(), "Scroll down")
        self.runner.assert_not_called()

    def finish(self):
        self.job.events.put(("done", 130 if self.job.stopping else 0))
        end = time.monotonic() + 2.0
        while self.s.job is not None and time.monotonic() < end:
            self.root.update()
            time.sleep(.005)
        self.assertIsNone(self.s.job)
        self.assertIsNone(self.live.bar)
        self.assertEqual(self.root.state(), "normal")

    def start(self, *, activate=True, apply=False, mic=False):
        live = self.live
        self.s.companion = {"enabled": True, "local_stt": True}
        live.activate.set(activate)
        live.apply.set(apply)
        live.mic.set(mic)
        live.bar_toggle.invoke()
        self.assertIsNone(live.bar)
        self.runner.assert_not_called()
        live.submit()
        self.root.update()
        self.runner.assert_called_once()
        self.assertEqual(self.root.state(), "withdrawn")
        self.assertFalse(live.bar.send.enabled)
        self.assertIn("Example.exe", live.bar.title())
        self.event("ready")
        return live.bar

    def event(self, status, **extra):
        self.live.receive(json.dumps(dict(event="live", status=status, **extra)) + "\n")
        self.root.update()

    def test_single_live_tab_switches_without_starting_or_forgetting_the_device(self):
        s = self.s
        self.assertNotIn("listen", s.nav)
        self.assertEqual(list(s.mode_buttons), ["listen", "live"])
        self.live.device, self.live.device_key, self.live.device_name = 0, "a"*64, "Test"
        s.mode_buttons["listen"].invoke()
        self.root.update()
        self.assertEqual(s.page, "listen")
        self.assertTrue(s.nav["live"].active)
        self.assertEqual(self.live.device, 0)
        s.mode_buttons["live"].invoke()
        self.root.update()
        self.assertEqual(s.page, "live")
        self.assertEqual(self.live.device_key, "a"*64)
        self.assertFalse(any(flag.get() for flag in (self.live.mic, self.live.apply, self.live.full)))
        self.runner.assert_not_called()

    def test_only_the_latest_phrase_is_displayed_never_logged_or_submitted(self):
        bar = self.start(mic=True)
        private = "private phrase " + "😀"*900
        msg = json.dumps(dict(event="heard", text=private)) + "\n"
        for part in (msg[:1800], msg[1800:9300], msg[9300:]):
            self.job.events.put(("out", part))
        self.job.events.put(("err", "private err"))
        end = time.monotonic() + 2
        while not bar.heard_row.entry.get() and time.monotonic() < end:
            self.root.update()
            time.sleep(.005)
        self.assertEqual(bar.heard_row.entry.get(), private)
        self.assertFalse(any(self.s.parts.values()))
        self.assertNotIn("private", self.s.log)
        self.assertEqual(self.live.text.get(), "")
        self.assertFalse(self.s.mode_buttons["listen"].enabled)
        bar.heard_row.toggle()
        bar.restore.invoke()
        self.root.update()
        row = self.live.heard_row
        self.assertTrue(row.hidden)
        self.assertEqual(row.entry.get(), "")
        self.live.receive('{"event":"heard","text":"second"}' + "\n")
        self.assertEqual(row.entry.get(), "")
        row.toggle()
        self.assertEqual(row.entry.get(), "second")
        self.live.receive('{"event":"heard","text":"third","status":"ready"}' + "\n")
        self.assertEqual(row.entry.get(), "second")
        self.job.followup.assert_not_called()
        self.finish()
        self.assertEqual(row._latest, "")
        self.assertNotIn("private", self.s.log)

    def test_wake_status_is_stable_until_the_cue_and_command(self):
        bar = self.start(mic=True)
        for stage in ("listening", "quiet", "speech", "transcribing"):
            self.event("listening", mic_stage=stage, mic=stage!="transcribing", awaiting_command=False)
            self.assertEqual(bar.status["text"], "Waiting for wake phrase")
            self.assertEqual(bar.mic["text"], "Microphone")
        self.event("listening", mic_stage="listening", mic=True, awaiting_command=True)
        self.assertEqual(bar.status["text"], "Speak your command now")
        self.event("stopped", outcome="stopped", reason="manual_stop")
        self.live.receive('{"event":"heard","text":"late"}\n')
        self.assertEqual(bar.heard_row.entry.get(), "")
        self.assertNotIn("late", str(self.live.result))

    def test_failed_reply_keeps_private_heard_row_until_the_real_end(self):
        screen = dict(WINDOW, window="monitor-1234567890abcdef", kind="monitor")
        self.live.bind(screen, (960, 600), (0, 0, 960, 600))
        bar = self.start(activate=False, mic=True)
        self.live.receive('{"event":"heard","text":"Local test phrase"}\n')
        self.event("listening", mic=True, mic_stage="quiet", awaiting_command=False,
                   voice_notice="speech_unavailable", mode="guide", frames=12, requests=0, applied=0)
        self.assertEqual(bar.status["text"], "No reply · repeat wake phrase")
        self.assertEqual(bar.heard_row.entry.get(), "")
        self.assertTrue(bar.heard_row.hidden)
        self.assertTrue(self.live.mic.get())
        self.assertFalse(self.live.apply.get() or self.live.full.get())
        self.assertIn("Guidance only", self.live.counters["text"])
        self.assertIn("No follow-up was recorded", self.s.status["text"])
        bar.restore.invoke()
        self.root.update()
        row = self.live.heard_row
        self.assertTrue(row.hidden)
        row.toggle()
        self.assertEqual(row.entry.get(), "Local test phrase")
        self.event("listening", mic=True, mic_stage="listening", awaiting_command=True, voice_notice="output_fallback")
        self.assertEqual(self.live.state["text"], "Tone · speak now")
        self.assertEqual(row.entry.get(), "Local test phrase")
        self.job.followup.assert_not_called()
        self.job.stop.assert_not_called()
        self.event("stopped", outcome="stopped", reason="time_limit", frames=12, requests=0, applied=0)
        self.finish()
        self.assertEqual(row._latest, "")
        self.assertNotIn("Local test phrase", self.s.log + str(self.live.result) + self.s.status["text"])
        self.assertEqual(self.live.state["text"], "Live ended · no input permission")
        self.assertIn("All Live permissions reset", self.live.counters["text"])
        self.assertIn("Requests 0", self.live.counters["text"])
        self.assertIn("timed out", self.s.status["text"])

    def test_confirmed_question_uses_only_the_grants_in_the_plan(self):
        self.live.text.set('Where is "Save"?')
        bar = self.start(activate=True, apply=True)
        args = self.runner.call_args.args[0]
        self.assertFalse(any(flag in args for flag in ("--apply", "--activate", "--full-access")))
        self.assertFalse(self.live.activate.get() or self.live.apply.get() or self.live.full.get())
        self.event("ready", mode="drive")
        self.assertIn("Guidance only", self.live.counters["text"])
        self.assertTrue(bar.active())

    def test_idle_control_cannot_start_or_grant_anything(self):
        self.assertFalse(self.live.compact.get())
        self.s.ask.return_value = False
        self.live.bar_toggle.invoke()
        self.live.submit()
        self.assertIsNone(self.live.bar)
        self.runner.assert_not_called()
        self.assertFalse(any(flag.get() for flag in (self.live.activate, self.live.apply, self.live.mic)))
        self.s.go("task")
        self.assertFalse(self.live.compact.get())

    def test_single_live_job_retains_scope_and_only_accepts_one_pending_followup(self):
        original = studio.tk.Toplevel.attributes
        calls = []
        def attributes(top, *args):
            calls.append(args)
            return original(top, *args)
        with patch.object(studio.tk.Toplevel, "attributes", attributes):
            bar = self.start()
        self.assertIn(("-topmost", True), calls)
        args = self.runner.call_args.args[0]
        self.assertIn("--report-owner", args)
        self.assertNotIn("--apply", args)
        self.assertNotIn("--mic", args)
        self.assertIn("Ready", bar.status["text"])
        self.assertIn("off", bar.mic["text"])
        self.assertEqual(len(self.live.text.trace_info()), 1)
        bar.entry.focus_force()
        self.root.update()
        bar.entry.insert(0, 'Show "Next"')
        self.assertTrue(bar.send.enabled)
        bar.entry.event_generate("<Return>")
        self.root.update()
        self.live.text.set("Second")
        self.assertFalse(bar.send.enabled)
        bar.submit()
        self.job.followup.assert_called_once_with('Show "Next"')
        self.event("working", origin="stdio")
        self.assertFalse(bar.send.enabled)
        self.event("guided", origin="stdio")
        bar.send.invoke()
        self.assertEqual(self.job.followup.call_count, 2)
        self.s.ask.assert_called_once()
        self.runner.assert_called_once()

    def test_toggle_on_during_live_and_restore_without_reset_or_caret_loss(self):
        self.live.submit()
        self.event("ready")
        self.assertIsNone(self.live.bar)
        self.live.text.set("A draft")
        self.live.entry.icursor(3)
        self.live.bar_toggle.invoke()
        self.root.update()
        bar = self.live.bar
        self.assertEqual(bar.entry.index("insert"), 3)
        bar.entry.icursor(1)
        bar.restore.invoke()
        self.root.update()
        self.assertEqual(self.live.entry.index("insert"), 1)
        self.assertEqual(self.live.text.get(), "A draft")
        self.assertFalse(self.live.text.trace_info())
        self.assertIsNone(self.live.bar)
        self.assertEqual(self.root.state(), "normal")
        self.live.bar_toggle.invoke()
        self.assertIsNot(self.live.bar, bar)
        bar.submit()
        bar.stop()
        self.job.followup.assert_not_called()
        self.job.stop.assert_not_called()
        self.runner.assert_called_once()

    def test_german_status_and_esc_use_original_session(self):
        i18n.set_language("de")
        self.s.render()
        bar = self.start(activate=True, apply=True, mic=True)
        self.assertEqual(self.live.bar_toggle.text, "Schwebende Leiste")
        self.event("listening", mic=True)
        self.assertEqual(bar.mic["text"], "Mikro an")
        self.event("paused", mic=False)
        self.assertEqual(bar.mic["text"], "Mikro pausiert")
        self.live.text.set("Zeige „Beispiel“")
        self.assertTrue(bar.send.enabled)
        bar.entry.focus_force()
        self.root.update()
        bar.entry.event_generate("<Escape>")
        self.root.update()
        self.job.stop.assert_called_once()
        self.finish()
        for flag in (self.live.apply, self.live.mic, self.live.activate, self.live.compact):
            self.assertFalse(flag.get())

    def test_unapproved_activation_or_duplicate_close_cannot_issue_commands(self):
        bar = self.start(activate=False)
        self.live.text.set("Unsaved")
        self.event("paused", mic=True, mode="drive")
        self.assertFalse(bar.send.enabled)
        self.assertIn("off", bar.mic["text"])
        bar.submit()
        self.job.followup.assert_not_called()
        self.event("activating", owner=101)
        self.job.grant_focus.assert_not_called()
        self.root.tk.call(bar.protocol("WM_DELETE_WINDOW"))
        self.job.stop.assert_called_once()
        self.assertEqual(self.live.text.get(), "Unsaved")

    def test_focus_race_preserves_a_declined_draft_and_never_resends_it(self):
        bar = self.start(activate=False)
        self.live.text.set("Show example")
        bar.submit()
        self.event("paused", origin="stdio")
        self.assertEqual(self.live.text.get(), "Show example")
        self.assertFalse(bar.send.enabled)
        self.event("idle")
        self.job.followup.assert_called_once_with("Show example")
        self.root.tk.call(bar.protocol("WM_DELETE_WINDOW"))
        self.job.stop.assert_called_once()
        self.assertIsNone(self.live.bar)

    def test_native_close_and_end_ignore_old_return_and_escape(self):
        bar = self.start()
        self.finish()
        bar.submit()
        bar.stop()
        self.job.stop.assert_not_called()
        self.runner.assert_called_once()
        self.assertFalse(self.live.text.trace_info())

    def test_failed_pin_keeps_the_full_session_visible(self):
        self.live.bar_toggle.invoke()
        with patch.object(studio.tk.Toplevel, "attributes", side_effect=studio.tk.TclError("pin unsupported")):
            self.live.submit()
        self.root.update()
        self.assertIsNone(self.live.bar)
        self.assertFalse(self.live.compact.get())
        self.assertEqual(self.root.state(), "normal")
        self.assertIn("Live continues", self.s.status["text"])
        self.job.stop.assert_not_called()

    def test_validated_entry_refuses_empty_or_multiline_text(self):
        bar = self.start()
        self.assertFalse(bar.send.enabled)
        for text in ("  ", "one\ntwo", "z"*1025):
            self.live.text.set(text)
            bar.submit()
            self.assertEqual(self.live.text.get(), text)
        self.job.followup.assert_not_called()
        self.assertEqual(bar.status["text"], "Check the request")

    def test_live_widths_leave_room_for_a_followup_and_both_actions(self):
        bar = self.start(apply=True, mic=True)
        self.event("idle")
        self.assertGreaterEqual(bar.entry.winfo_width(), self.s.d(226))
        for button in (self.live.bar_toggle, bar.send, bar.end, bar.restore):
            self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth()-1)
        self.assertGreaterEqual(bar.status.winfo_width(), bar.status.winfo_reqwidth())
        self.assertGreaterEqual(bar.heard_row.entry.winfo_width(), self.s.d(180))
        self.assertGreaterEqual(bar.heard_row.winfo_height(), self.s.d(36))
        self.assertLessEqual(bar.winfo_height(), self.s.d(136))

    def test_long_translations_and_microphone_state(self):
        self.start(apply=True, mic=True)
        for lang in i18n.LANGUAGES:
            with self.subTest(lang=lang):
                self.live.bar.dismiss()
                i18n.set_language(lang)
                self.live.bar_toggle.invoke()
                bar = self.live.bar
                self.event("tracking", mic=True)
                self.assertEqual(bar.mic["text"], i18n.tr("Mikro an", "Mic on"))
                for status in ("listening", "idle", "busy", "paused", "working", "unverified", "needs_input"):
                    self.event(status, mic=status == "listening")
                    self.assertGreaterEqual(bar.status.winfo_width(), bar.status.winfo_reqwidth(), status)
                    self.assertGreater(bar.entry.winfo_width(), self.s.d(180), status)
                for notice in ("speech_unavailable", "wake_missed", "output_fallback"):
                    self.event("listening", mic=True, mic_stage="listening", voice_notice=notice,
                               awaiting_command=notice == "output_fallback")
                    self.assertGreaterEqual(bar.status.winfo_width(), bar.status.winfo_reqwidth(), notice)


if __name__ == "__main__":
    unittest.main()
