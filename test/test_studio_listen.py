"""Silent checks for the listening page. GUI cases need the isolated Linux fixture."""
import json
import os
from pathlib import Path
import queue
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import tkinter as tk
except ImportError as exc:
    raise unittest.SkipTest("Tk unavailable") from exc

import skyuse_listen
from skydive_pipeline import live_voice, studio_i18n, studio_listen as ui, studio_live


VOICE = live_voice.Voice(word="Aurora", answer="I'm listening.", mode="ack", wait=8)
LOCAL = {"enabled": True, "local_stt": True}
KEY = "a" * 64
BAR = ui._ListenBar


def event(status, **extra):
    return json.dumps(dict(event="listen", status=status, **extra)) + "\n"


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        self.args = dict(platform="win32", companion=LOCAL, stt="whisper:small", voice=VOICE)

    def test_default_is_draft_only_with_no_live_or_cloud_options(self):
        for platform in ("linux", "darwin", "win32"):
            with self.subTest(platform=platform), patch.dict(os.environ, WAYLAND_DISPLAY="wayland-fake"):
                plan = ui.listen_plan(**dict(self.args, platform=platform))
                self.assertEqual(plan.args, ("listen", "--mic", "--stt", "whisper:small", "--stdio",
                                             "--lang", "en", "--seconds", "0", *VOICE.args()))
                opts = skyuse_listen.arguments(plan.args[1:])
                self.assertFalse(opts.activate or opts.apply or opts.full_access or opts.report_owner)
                self.assertTrue(opts.mic and opts.stdio)
                self.assertEqual(live_voice.Voice.from_options(opts), VOICE)
                self.assertNotIn("Whisper Small", plan.disclosure)
                for phrase in ("Draft only", VOICE.word, VOICE.answer, "Until stopped", "Esc in Studio", "Speech recognition runs on this device."):
                    self.assertIn(phrase, plan.disclosure)

    def test_extra_spelling_is_disclosed_and_preserved_by_the_listener(self):
        voice = live_voice.Voice(word="Aurora", alternate="Arora")
        plan = ui.listen_plan(**dict(self.args, voice=voice, full_access=True))
        self.assertIn("Arora", plan.disclosure)
        with patch.object(skyuse_listen.sys, "platform", "win32"):
            self.assertEqual(live_voice.Voice.from_options(skyuse_listen.arguments(plan.args[1:])), voice)

    def test_full_scope_device_and_time_match_consent_and_the_worker(self):
        studio_i18n.set_language("de")
        plan = ui.listen_plan(**self.args, full_access=True, seconds=600, device=0, device_key=KEY,
                              device_name="Example microphone")
        with patch.object(skyuse_listen.sys, "platform", "win32"):
            opts = skyuse_listen.arguments(plan.args[1:])
        self.assertTrue(opts.activate and opts.apply and opts.full_access and opts.report_owner)
        self.assertEqual((opts.mic_device, opts.mic_device_key, opts.seconds), (0, KEY, 600))
        for item in ("Vollzugriff", "10 Minuten", "Example microphone", "Outlook", "Tastatur"):
            self.assertIn(item, plan.disclosure)
        self.assertNotIn(KEY, plan.disclosure)
        self.assertNotIn("Example microphone", plan.args)

    def test_invalid_profiles_devices_and_grants_never_become_commands(self):
        for change in (dict(platform="darwin", full_access=True), dict(platform="linux", full_access=True),
                       dict(full_access=1), dict(companion={}), dict(companion={"enabled": True}),
                       dict(stt="remote"), dict(voice=None), dict(seconds=True), dict(seconds=-1),
                       dict(device=3), dict(device=-1, device_key=KEY), dict(device=True, device_key=KEY),
                       dict(device_key=KEY), dict(device=1, device_key="invalid")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                ui.listen_plan(**dict(self.args, **change))


class Flag:
    def __init__(self, value=False):
        self.set(value)

    def get(self):
        return self.value

    def trace_add(self, mode, callback):
        assert mode == "write"
        self.on_write = callback

    def set(self, value):
        self.value = value
        if hasattr(self, "on_write"):
            self.on_write()


class LiveVoiceTests(unittest.TestCase):
    """Only Studio's event consumer, with in-memory UI and a synthetic child."""

    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        status = {"text": ""}
        self.s = s = SimpleNamespace(root=object(), page="live", platform="win32", job=Mock(stopping=False),
                                     stop=Mock(), render=Mock(), status=status,
                                     note=Mock(side_effect=lambda text, *_: status.update(text=text)))
        with patch.object(tk, "BooleanVar", side_effect=lambda *a, **k: Flag(k.get("value", False))), \
             patch.object(tk, "StringVar", return_value=Flag("")), patch.object(live_voice, "load", return_value=VOICE):
            self.live = live = studio_live.Live(s)
        live.action, live.state, live.counters, live.phone_button = Mock(), Mock(), Mock(), Mock()
        live.mic.set(True)

    def send(self, stage, notice, *, armed=False, mic=True, mode="guide", status="listening"):
        self.live.receive(json.dumps(dict(event="live", status=status, mic_stage=stage,
                                          mic=mic, awaiting_command=armed, voice_notice=notice,
                                          mode=mode, frames=12, requests=0, applied=0)) + "\n")
        return self.live.state.configure.call_args.kwargs["text"]

    def test_failed_reply_keeps_session_and_cannot_grant_input(self):
        live, s = self.live, self.s
        for stage in ("opening", "listening", "quiet", "speech", "transcribing"):
            label = self.send(stage, "speech_unavailable", mic=stage not in ("opening", "transcribing"), mode="drive")
            self.assertEqual(label, "No reply. Repeat the wake phrase")
            self.assertTrue(live.waiting)
            self.assertFalse(live.apply.get() or live.full.get() or live.activate.get())
            self.assertIn("Guidance only", live.counters.configure.call_args.kwargs["text"])
        s.note.assert_called_once()
        self.assertIn("No follow-up was recorded", s.status["text"])
        self.assertTrue(live.ready and live.mic.get())
        self.assertFalse(live.result)
        s.stop.assert_not_called()
        s.job.followup.assert_not_called()
        self.assertEqual(self.send("listening", ""), "Waiting for wake phrase")
        self.assertEqual(s.status["text"], "")

    def test_tone_does_not_prompt_before_input_is_ready_and_stop_keeps_priority(self):
        live, s = self.live, self.s
        live.apply.set(True)
        self.assertEqual(self.send("quiet", "output_fallback"), "Waiting for wake phrase")
        self.assertEqual(self.send("opening", "output_fallback", armed=True, mic=False), "Starting microphone")
        self.assertEqual(self.send("listening", "output_fallback", armed=True, mode="drive"), "Speak now")
        self.assertIn("Input allowed", live.counters.configure.call_args.kwargs["text"])
        self.assertIn("tone", s.status["text"])
        s.note("Newer feedback")
        self.assertEqual(self.send("speech", "output_fallback", armed=True), "Hearing you")
        self.assertEqual(s.status["text"], "Newer feedback")
        s.job.stopping = True
        self.send("quiet", "wake_missed")
        self.assertEqual(s.status["text"], "Newer feedback")
        live.receive('{"event":"live","status":"stopped","reason":"user_stop","voice_notice":"wake_missed"}\n')
        self.assertNotIn("voice_notice", live.result)
        live.ended(live.result)
        self.assertEqual(live.state.configure.call_args.kwargs["text"], "Live ended with input enabled")
        self.assertFalse(live.mic.get() or live.apply.get())

    def test_microphone_and_control_are_never_inferred_from_an_event(self):
        self.live.mic.set(False)
        label = self.send("listening", "output_fallback", armed=True, mode="drive")
        self.assertEqual(label, "Ready for a request")
        counters = self.live.counters.configure.call_args.kwargs["text"]
        self.assertIn("Guidance only", counters)
        self.assertNotIn("Mic on", counters)
        self.assertFalse(self.live.mic.get() or self.live.listening or self.live.apply.get())
        self.s.note.assert_not_called()

    def test_waiting_does_not_flash_over_an_unresolved_request(self):
        for stage in ("quiet", "speech", "transcribing", "listening"):
            label = self.send(stage, "", status="needs_input", mic=stage != "transcribing")
            self.assertEqual(label, "Check the target window")
            self.assertTrue(self.live.waiting)
            self.assertNotIn("Mic on", self.live.counters.configure.call_args.kwargs["text"])
        label = self.send("listening", "output_fallback", status="needs_input", armed=True)
        self.assertEqual(label, "Speak now")


class ListenerTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        live = SimpleNamespace(voice=VOICE, text=Flag(""), device=0, device_key=KEY,
                               device_name="Local test input", reset=Mock(), submit=Mock())
        self.job = Mock(stopping=False)
        self.job.grant_focus.return_value = True
        self.s = s = SimpleNamespace(root=object(), page="listen", operation="", live=live, platform="win32",
                                     companion=LOCAL, stt=Flag("whisper:small"), job=None, closing=False,
                                     ask=Mock(return_value=True), note=Mock(), render=Mock(), go=Mock(),
                                     stop=Mock(side_effect=lambda: setattr(self.job, "stopping", True)))
        s.run = Mock(side_effect=self.start)
        self.bar = Mock()
        self.indicator = self.enterContext(patch.object(ui, "_ListenBar", return_value=self.bar))
        with patch.object(tk, "BooleanVar", return_value=Flag()):
            self.listener = ui.Listener(s)
        p = self.listener
        p.preview, p.review_button, p.clear_button = Mock(), Mock(), Mock()
        p.state, p.stop_button, p.scope, p.action = Mock(), Mock(), Mock(), Mock()
        p.locked = [p.action]

    def start(self, args, label, callback):
        self.indicator.assert_called_once_with(self.listener, full_access="--full-access" in args)
        self.s.operation, self.s.job = args[0], self.job
        self.listener.busy(True)

    def test_consent_or_bar_failure_keeps_microphone_off(self):
        p = self.listener
        self.s.ask.return_value = False
        self.assertEqual(p.submit(), "break")
        self.indicator.assert_not_called()
        self.s.run.assert_not_called()
        self.s.ask.return_value = True
        self.indicator.side_effect = tk.TclError("Unavailable")
        p.submit()
        self.s.run.assert_not_called()
        self.assertIsNone(p.bar)
        self.assertIn("microphone stays off", self.s.note.call_args.args[0])

    def test_recoverable_voice_notices_never_become_commands(self):
        p = self.listener
        p.submit()
        for notice, armed, label in (("wake_missed", False, "Wake phrase not recognized"),
                                      ("speech_unavailable", False, "No reply. Repeat the wake phrase"),
                                      ("output_fallback", True, "Speak now")):
            p.receive(event("listening", mic=True, mic_stage="listening", voice_notice=notice, awaiting_command=armed))
            self.assertEqual(self.bar.show.call_args.args[0], label)
            self.assertEqual(p.state.configure.call_args.kwargs["text"], label)
            self.assertNotIn(VOICE.word, str(self.s.note.mock_calls) + str(self.bar.mock_calls))
            self.assertFalse(p.result or p.draft or p.full.get() or p.authorized)
        self.s.stop.assert_not_called()
        self.job.followup.assert_not_called()
        p.receive(event("error", outcome="error", reason="speech_unavailable", voice_notice="wake_missed"))
        self.assertIn("Session ended", ui.feedback(p.result))
        self.assertNotIn("wake phrase", ui.feedback(p.result))

    def test_no_second_launch_and_no_overwrite_on_failed_restart(self):
        p = self.listener
        p.draft = "Existing draft"
        self.s.ask.side_effect = [False, True, True]
        p.submit()
        self.indicator.assert_not_called()
        self.s.run.side_effect = None
        p.submit()
        self.assertEqual(p.draft, "Existing draft")
        self.bar.close.assert_called_once_with()
        self.assertIsNone(p.bar)
        self.assertFalse(p.authorized)

    def test_recognition_stays_out_of_bar_notes_and_other_pages(self):
        p = self.listener
        p.submit()
        p.submit()
        self.s.run.assert_called_once()
        for stage in ("warming", "quiet", "listening", "speech", "transcribing", "speaking"):
            p.receive(event("listening", mic=True, mic_stage=stage, voice_notice="private notice"))
        p.receive(event("listening", mic_stage="listening", awaiting_command="malformed"))
        p.receive(event("listening", mic_stage="quiet", mic=True, voice_notice="no_speech"))
        self.assertIn("No speech", self.s.note.call_args.args[0])
        self.assertTrue(self.bar.show.call_args.args[2])
        self.job.grant_focus.assert_not_called()
        self.s.stop.assert_not_called()
        self.s.live.submit.assert_not_called()
        p.receive(event("draft", draft="Old request"))
        raw = event("draft", draft="Private text ✨")
        for chunk in (raw[:3], raw[3:-3], raw[-3:]):
            p.receive(chunk)
        self.assertEqual(p.draft, "Private text ✨")
        self.assertEqual(self.s.live.text.get(), "")
        self.assertEqual(self.s.live.device, 0)
        self.assertEqual(p.tail, "")
        self.assertEqual(p.result, {})
        p.review()
        self.s.go.assert_not_called()
        p.review_button.set_enabled.assert_called_with(False)
        for private in (VOICE.word, VOICE.answer, "Private text", "private notice", "Old request", KEY):
            self.assertNotIn(private, str(self.bar.mock_calls) + str(self.s.note.mock_calls))

    def test_corrupt_mixed_or_stale_lines_never_supply_drafts(self):
        p = self.listener
        p.submit()
        p.receive('[]\nnull\n{"event":"live","status":"draft","draft":"wrong"}\n{bad}\n')
        for data in (None, {}, "a\nb", "", "  ", "x" * 1025):
            p.receive(event("draft", draft=data))
        p.receive(event("working", draft="wrong"))
        self.assertFalse(p.draft)
        p.receive(event("draft", draft="😀" * 1024))
        self.assertEqual(p.draft, "😀" * 1024)
        self.s.job = Mock(stopping=False)
        p.receive(event("draft", draft="wrong"))
        p.stop()
        self.assertEqual(p.draft, "😀" * 1024)
        self.s.stop.assert_not_called()

    def test_only_final_status_survives_stop_and_review_never_runs_a_command(self):
        p, s = self.listener, self.s
        s.live.text.set("Earlier task")
        p.submit()
        p.receive(event("draft", draft="Proposed task"))
        p.stop()
        p.receive(event("draft", draft="Late task"))
        p.receive(event("stopped", outcome="stopped", reason="manual_stop", draft="private"))
        p.receive(event("error", outcome="error", reason="late"))
        self.assertEqual(p.result, dict(event="listen", status="stopped", outcome="stopped", reason="manual_stop"))
        s.job = None
        p.ended(p.result)
        p.finished(p.result)
        self.bar.close.assert_called_once_with()
        self.assertEqual(p.draft, "Proposed task")
        self.assertEqual((s.live.device, s.live.device_name, s.live.device_key), (None, "", ""))
        s.ask.return_value = False
        p.review()
        self.assertEqual(s.live.text.get(), "Earlier task")
        s.go.assert_not_called()
        s.ask.return_value = True
        p.review()
        self.assertEqual(s.live.text.get(), "Proposed task")
        s.live.reset.assert_called_once_with()
        s.go.assert_called_once_with("live")
        s.live.submit.assert_not_called()
        s.run.assert_called_once()
        self.job.followup.assert_not_called()
        self.assertFalse(p.draft)

    def test_worker_cannot_upgrade_a_draft_job(self):
        p = self.listener
        p.submit()
        p.full.set(True)
        p.receive(event("activating", owner=101, requests=1, full_access=True))
        self.job.grant_focus.assert_not_called()
        self.s.stop.assert_called_once_with()

    def test_one_focus_reply_per_authorized_command_and_no_silent_retries(self):
        p = self.listener
        p.toggle_permission()
        p.submit()
        self.assertIn("--report-owner", self.s.run.call_args.args[0])
        p.receive(event("draft", draft="Unexpected text"))
        self.assertFalse(p.draft)
        focus = event("activating", owner=101, requests=1, full_access=True)
        p.receive(event("working", requests=1, full_access=True) + focus + focus)
        self.job.grant_focus.assert_called_once_with(101)
        self.s.stop.assert_called_once_with()
        self.s.job = None
        p.ended({})
        self.assertFalse(p.full.get() or p.authorized)

    def test_failed_focus_handshake_stops_and_never_appears_in_the_bar(self):
        p = self.listener
        p.toggle_permission()
        p.submit()
        self.job.grant_focus.return_value = False
        p.receive(event("activating", owner=9876543, requests=1, full_access=True))
        self.job.grant_focus.assert_called_once_with(9876543)
        self.s.stop.assert_called_once_with()
        self.assertNotIn("9876543", str(self.bar.mock_calls))

    def test_unmapping_indicator_stops_only_its_live_owner_and_disposal_is_idempotent(self):
        bar = BAR.__new__(BAR)
        bar.listener, bar.closed = self.listener, False
        bar.close = Mock()
        self.indicator.return_value = bar
        self.listener.submit()
        bar._lost(SimpleNamespace(widget=object()))
        self.s.stop.assert_not_called()
        bar._lost(SimpleNamespace(widget=bar))
        self.s.stop.assert_called_once_with()
        self.listener.dispose()
        self.listener.dispose()
        bar.stop()
        bar.close.assert_called_once_with()
        self.s.stop.assert_called_once_with()
        self.assertIsNone(self.listener.bar)


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1",
                     "Requires the isolated Studio Xvfb fixture")
class ListeningPageTests(unittest.TestCase):
    def test_profile_edits_stay_local_until_save_or_start_and_survive_redraw(self):
        import skyuse_studio
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        self.enterContext(patch.object(live_voice, "load", return_value=VOICE))
        store = self.enterContext(patch.object(live_voice, "save"))
        root = tk.Tk()
        self.addCleanup(root.destroy)
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(exc)
        s = skyuse_studio.Studio(root, platform="win32", runner=Mock(), auto_status=False)
        s.companion = LOCAL
        s.ask = Mock(return_value=False)
        s.go("listen")
        root.update()
        p = s.listener
        fields = p.profile
        self.assertFalse(fields.save_button.winfo_ismapped())
        self.assertEqual((fields.wake.get(), fields.reply.get()), (VOICE.word, VOICE.answer))
        self.assertEqual(fields.menu.widget.winfo_rooty(), fields.output.winfo_rooty())
        self.assertEqual(fields.menu.widget.winfo_height(), fields.output.winfo_height())
        self.assertFalse(p.preview.winfo_ismapped())
        p.scope.configure(text="Check " * 24)
        root.update()
        self.assertGreaterEqual(p.scope.winfo_height(), p.scope.winfo_reqheight())
        p.scope_hint()
        s._local_scan = SimpleNamespace(pending=True, result=None, timer=None)
        p.action.invoke()
        self.assertIn("Checking", s.status["text"])
        s.ask.assert_not_called()
        s._local_scan.pending = False
        s._local_scan.result = SimpleNamespace(local_stt=True, speech_models=())
        fields.wake.focus_force()
        root.update()
        p.speech_changed()
        self.assertEqual(root.focus_get(), fields.wake)
        self.assertEqual(p.action.text, "Set up speech")
        with patch.object(s, "install_speech") as get_pack:
            p.action.invoke()
            get_pack.assert_called_once_with()
        s._local_scan.result.speech_models = (s.stt.get(),)
        p.speech_changed()
        self.assertEqual(p.action.text, "Switch on")
        s.runner.assert_not_called()
        fields.wake.delete(0, "end")
        fields.wake.insert(0, "Stop")
        p.action.invoke()
        self.assertIn("reserved", s.status["text"])
        s.ask.assert_not_called()
        fields.word.set("North Star")
        fields.answer.set("Ready to help")
        # Click the visible chevron, navigate the native list and commit with Return.
        box = fields.output
        x, y = box.winfo_width() - s.d(16), box.winfo_height() // 2
        self.assertIn("downarrow", box.identify(x, y))
        self.assertNotIn("downarrow", box.identify(x, 2))
        box.event_generate("<ButtonPress-1>", x=x, y=y)
        root.update()
        popup = root.tk.call("ttk::combobox::PopdownWindow", str(box))
        self.assertTrue(root.tk.call("winfo", "ismapped", popup))
        listing = str(popup) + ".f.l"
        root.tk.call("event", "generate", listing, "<KeyPress-Up>")
        root.tk.call("event", "generate", listing, "<KeyPress-Return>")
        root.update()
        self.assertFalse(root.tk.call("winfo", "ismapped", popup))
        self.assertTrue(fields.save_button.winfo_ismapped())
        self.assertEqual(fields.mode, "replies")
        with patch.object(s.live, "voice_settings", side_effect=lambda: self.assertEqual(
                s.live.edit_voice, fields.read())) as show:
            fields.advanced.invoke()
            show.assert_called_once()
        self.assertIsNone(s.live.edit_voice)
        self.assertTrue(fields.menu.widget.enabled)
        s.render()
        root.update()
        self.assertEqual(fields.wake.get(), "North Star")
        p.action.invoke()
        self.assertIn("North Star", s.ask.call_args.args[1])
        self.assertIn("Ready to help", s.ask.call_args.args[1])
        self.assertEqual(s.live.voice, VOICE)
        s.runner.assert_not_called()
        store.assert_not_called()
        with patch.object(live_voice, "save", side_effect=OSError):
            fields.save_button.invoke()
            self.assertTrue(fields.dirty)
            self.assertEqual(s.live.voice, VOICE)
        fields.save_button.invoke()
        root.update()
        store.assert_called_once_with(s.live.voice)
        self.assertFalse(fields.dirty)
        self.assertFalse(fields.save_button.winfo_ismapped())
        self.assertEqual(s.live.voice.answer, "Ready to help")
        fields.output.current(2)
        fields.output.event_generate("<<ComboboxSelected>>")
        root.update()
        self.assertTrue(fields.fallback.winfo_ismapped())
        self.assertEqual(str(fields.reply["state"]), "disabled")
        self.assertEqual(fields.read().mode, "off")
        self.assertEqual(fields.read().answer, "Ready to help")
        p.accept_voice(VOICE)
        root.update()
        self.assertEqual(fields.wake.get(), VOICE.word)
        self.assertFalse(fields.dirty)
        self.assertFalse(errors)

    def test_visible_indicator_draft_and_release_on_indicator_loss(self):
        import skyuse_studio
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        studio_i18n.set_language("en")
        self.enterContext(patch.object(live_voice, "load", return_value=VOICE))
        root = tk.Tk()
        self.addCleanup(root.destroy)
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(exc)
        job = Mock(terminal=False, stopping=False, tty=None, events=queue.SimpleQueue())
        job.stop.side_effect = lambda: setattr(job, "stopping", True)
        s = skyuse_studio.Studio(root, platform="win32", runner=Mock(return_value=job), auto_status=False)
        s.ask = Mock(return_value=True)
        s.companion = LOCAL
        s.go("listen")
        p = s.listener
        root.update()
        self.assertIsNone(p.bar)
        scroll = next(w for w in p.preview.master.winfo_children() if w is not p.preview)
        self.assertFalse(scroll.winfo_ismapped())
        p.draft = "test " * 200
        p._display_draft()
        root.update()
        self.assertTrue(scroll.winfo_ismapped())
        p.discard()
        root.update()
        self.assertFalse(scroll.winfo_ismapped())
        p.times[600].invoke()
        p.profile.word.set("Morning star")
        p.profile.answer.set("I can hear you")
        p.action.invoke()
        root.update()
        arguments = s.runner.call_args.args[0]
        self.assertEqual(arguments[arguments.index("--wake-word") + 1], "Morning star")
        self.assertIn("--acknowledgement=I can hear you", arguments)
        self.assertNotIn("--full-access", arguments)
        self.assertEqual(s.live.voice, VOICE)
        self.assertFalse(p.profile.menu.widget.enabled)
        self.assertTrue(p.bar.winfo_viewable() and p.stop_button.enabled)
        self.assertEqual(p.bar.scope["text"], "Draft only")
        self.assertFalse(p.action.enabled or p.voice_button.enabled)
        self.assertLess(p.bar.winfo_width(), root.winfo_width() // 2)
        job.events.put(("out", event("listening", mic=True, mic_stage="listening")))
        job.events.put(("out", event("draft", draft="Local sample")))
        def wait_until(check):
            timeout = time.monotonic() + 2
            while not check() and time.monotonic() < timeout:
                root.update()
                time.sleep(.005)
            self.assertTrue(check(), errors)
        wait_until(lambda: bool(p.draft))
        self.assertEqual(p.preview.get("1.0", "end-1c"), "Local sample")
        self.assertNotIn("Local sample", s.log + str(s.parts) + p.bar.status["text"])
        p.bar.withdraw()
        wait_until(lambda: job.stopping)
        job.events.put(("out", event("stopped", outcome="stopped", reason="manual_stop")))
        job.events.put(("done", 0))
        wait_until(lambda: s.job is None)
        self.assertIsNone(p.bar)
        self.assertTrue(p.review_button.enabled and p.action.enabled)
        p.review_button.invoke()
        self.assertEqual(s.page, "live")
        self.assertEqual(s.live.text.get(), "Local sample")
        s.runner.assert_called_once()
        self.assertFalse(errors)


if __name__ == "__main__":
    unittest.main()
