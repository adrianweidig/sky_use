"""Exercise the hands-free worker with synthetic speech, Windows handles and desktop sessions."""
import asyncio
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import ctypes
from io import StringIO
from itertools import combinations
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "test")]
import skyuse_dictate as dictate
import skyuse_listen as cli
from skydive_pipeline import companion_live, desktop_actions, live_listener, local_speech_output, voice_guard
from test_live_desktop import FIRST, GRANT, SECOND, Source


class ListeningProtocol(unittest.TestCase):
    def test_microphone_required_and_windows_control_is_all_or_nothing(self):
        opts = cli.arguments(["--mic"])
        self.assertFalse(opts.activate or opts.apply or opts.full_access or opts.provider)
        self.assertEqual((opts.seconds, opts.decider, opts.speak), (0, "local", "replies"))
        with patch.object(sys, "platform", "win32"):
            self.assertTrue(cli.arguments(["--mic", *GRANT]).full_access)
            partial = (["--mic", *flags] for n in (1, 2) for flags in combinations(GRANT, n))
            for args in ([], ["--mic", "--report-owner"], ["--mic", "--text", "SecretSentinel"],
                         ["--mic", "--mic-device", "7"], ["--mic", "--mic-device-key", "a" * 64],
                         ["--mic", "--seconds", "-1"], ["--mic", "--seconds", "86401"], *partial):
                with self.subTest(args=args), redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit) as exc:
                    cli.arguments(args)
                self.assertEqual(exc.exception.code, 2)
                self.assertNotIn("Sentinel", err.getvalue())
        with patch.object(sys, "platform", "linux"), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            cli.arguments(["--mic", *GRANT])

    def test_missing_local_model_or_busy_microphone_never_starts_listener(self):
        stt = SimpleNamespace(is_local=Mock(return_value=True), problem=Mock())
        self.enterContext(patch.dict(sys.modules, {"freefall.audio": SimpleNamespace(local_speech=stt)}))
        self.enterContext(patch.dict(os.environ))
        self.enterContext(patch.object(cli.signal, "signal"))
        run = self.enterContext(patch.object(cli.Listener, "run"))
        lease = self.enterContext(patch.object(cli, "microphone_lease", side_effect=cli.VoiceBusy))
        for extra, problem, reason in ((["--core-only"], None, "companion_required"),
                                       ([], "SetupSentinel", "dictation_model"), ([], None, "microphone_busy")):
            stt.problem.return_value = problem
            with self.subTest(reason=reason), redirect_stdout(StringIO()) as out:
                self.assertEqual(cli.main(["--mic", *extra]), 1)
                self.assertEqual(json.loads(out.getvalue())["reason"], reason)
                self.assertNotIn("Sentinel", out.getvalue())
                self.assertEqual((os.environ["HF_HUB_OFFLINE"], os.environ["TRANSFORMERS_OFFLINE"]), ("1", "1"))
        lease.assert_called_once_with()
        run.assert_not_awaited()

    def test_stdio_accepts_only_stop_or_pending_activation_never_commands(self):
        for chunks, reason in (([b'{"op":"a', b'sk","text":"Jarvis, open Test"}\n'], "invalid_request"),
                               ([b'{"op":"activate","text":"open Test"}\n'], "invalid_request"),
                               ([b'{"op":"status"}\n'], "invalid_request"),
                               ([b'{"op":"stop"}\n'], "user_stop"), ([b""], "input_closed")):
            inbox = live_listener.ListenInbox()
            with self.subTest(chunks=chunks), patch.object(companion_live, "os", read=Mock(side_effect=chunks)):
                inbox.read(123)
                self.assertEqual(inbox.reason, reason)
                self.assertIsNone(inbox.take()[0])
        inbox = live_listener.ListenInbox()
        inbox.submit("activate")
        self.assertIsNone(inbox.activation)
        inbox.activation = False
        inbox.submit("activate")
        self.assertTrue(inbox.activation)
        self.assertIsNone(inbox.take()[0])


class ListenerGuard(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(voice_guard, "sys", SimpleNamespace(platform="win32")))
        self.dll = self.enterContext(patch.object(ctypes, "WinDLL", create=True)).return_value

    def test_exclusive_lease_releases_own_handle_on_collision_update_or_exception(self):
        self.dll.CreateEventW.return_value = 75
        self.enterContext(patch.object(ctypes, "set_last_error", create=True))
        last_error = self.enterContext(patch.object(ctypes, "get_last_error", create=True))
        update = self.enterContext(patch.object(voice_guard.session_access, "event_exists"))
        for duplicate, updating in ((True, False), (False, True), (False, False)):
            last_error.return_value = 183 if duplicate else 0
            update.return_value = updating
            self.dll.reset_mock()
            error = voice_guard.VoiceBusy if duplicate or updating else KeyboardInterrupt
            with self.subTest(duplicate=duplicate, updating=updating), self.assertRaises(error):
                with voice_guard.microphone_lease():
                    raise KeyboardInterrupt
            self.dll.CloseHandle.assert_called_once_with(75)
            self.dll.SetEvent.assert_not_called()

    def test_escape_is_the_only_key_checked_and_precedes_desktop_queries(self):
        self.dll.GetAsyncKeyState.return_value = 0x8000
        self.assertEqual(voice_guard._desktop_check()(True), "manual_stop")
        self.dll.GetAsyncKeyState.assert_called_once_with(0x1B)
        self.dll.OpenInputDesktop.assert_not_called()

    def test_locked_desktop_closes_its_query_handle_and_prevents_listening(self):
        def name(handle, kind, value, size, length):
            value.value = "Winlogon"
            return True

        self.dll.GetAsyncKeyState.return_value = 0
        self.dll.OpenInputDesktop.return_value = 76
        self.dll.GetUserObjectInformationW.side_effect = name
        inbox = live_listener.ListenInbox()
        with patch.object(voice_guard, "threading"), voice_guard.stop_guard(inbox, 0):
            self.assertEqual(inbox.reason, "desktop_unavailable")
        self.dll.CloseDesktop.assert_called_once_with(76)

    def test_watchdog_stops_on_deadline_and_joins_without_a_real_thread(self):
        inbox = live_listener.ListenInbox()
        threading = self.enterContext(patch.object(voice_guard, "threading"))
        worker = Mock()
        threading.Thread.side_effect = lambda **kw: worker
        worker.start.side_effect = lambda: threading.Thread.call_args.kwargs["target"]()
        threading.Event.return_value.wait.side_effect = [False, True]
        self.enterContext(patch.object(voice_guard, "time", monotonic=Mock(side_effect=[10., 11.])))
        self.enterContext(patch.object(voice_guard, "_desktop_check", return_value=lambda display: None))
        with voice_guard.stop_guard(inbox, 1):
            self.assertEqual(inbox.reason, "time_limit")
        threading.Event.return_value.set.assert_called_once()
        worker.join.assert_called_once()


class ListeningTurns(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events = []
        self.source = Source()
        self.desktop = Mock(return_value=self.source)
        self.native = Mock()
        self.enterContext(patch.dict(sys.modules, {"skyuse": SimpleNamespace(Desktop=self.desktop),
                                                   "sky": SimpleNamespace(K=self.native), "freefall": None}))
        self.enterContext(patch.dict(os.environ, SKYUSE_STUDIO_PID="123"))
        self.enterContext(patch.object(companion_live, "sys", SimpleNamespace(platform="win32")))
        self.guard = self.enterContext(patch.object(voice_guard, "stop_guard", return_value=nullcontext()))
        self.foreground = self.enterContext(patch.object(voice_guard, "foreground", return_value=FIRST))
        self.execute = self.enterContext(patch.object(desktop_actions, "execute"))
        self.say = self.enterContext(patch.object(local_speech_output, "speak", return_value=True))
        self.read = self.enterContext(patch.object(dictate, "transcribe", side_effect=self.transcribe))

    async def transcribe(self, stt):
        report, session = dictate._mic_status.get()
        self.assertTrue(session._active)
        self.assertIsNone(self.source.token, "Do not retain a control session between utterances")
        report("listening")
        value = next(self.turns)
        if callable(value):
            return await value()
        if isinstance(value, Exception):
            raise value
        report("speech")
        report("transcribing")
        return value

    async def listen(self, *turns, access=True, speak="off", reason="voice_stop", decider="local"):
        with patch.object(sys, "platform", "win32"):
            opts = cli.arguments(["--mic", "--lang", "de", "--wake-word", "Jarvis", "--speak", speak,
                                  "--acknowledgement", "Ja, Sir.", "--decider", decider, *(GRANT if access else [])])
        self.worker = live_listener.Listener(opts, self.events.append)
        self.turns = iter(turns)
        final = await asyncio.wait_for(self.worker.run(), 2)
        self.events.append(final)
        self.assertEqual(final["reason"], reason)
        self.assertFalse(final["mic"] or final["awaiting_command"] or final["mic_stage"])
        self.assertTrue(all(e["event"] == "listen" and e["frames"] == 0 for e in self.events))
        self.assertFalse(self.worker.speech.session._active)
        self.assertIsNone(self.worker.speech.deadline)
        self.assertIsNone(self.worker.speech.queued)
        self.assertIsNone(self.worker.controller)
        self.assertIsNone(self.worker.spoken_window)
        self.assertIsNone(self.worker.inbox.interrupt)
        self.assertIsNone(self.worker.inbox.notify)
        self.assertIsNone(self.source.token)
        self.source.frames.assert_not_called()
        self.assertFalse(self.source.calls("skyuse_observe") or self.source.calls("skyuse_inspect"))
        report = json.dumps([e for e in self.events if e["status"] != "draft"])
        for secret in ("Sentinel", "Jarvis", "Ja, Sir.", FIRST, SECOND, "HiddenEditor"):
            self.assertNotIn(secret, report)
        return final

    async def test_only_one_explicit_wake_turn_reaches_draft_without_a_desktop(self):
        draft = "Vollzugriff, öffne TestSentinel"
        final = await self.listen("HintergrundSentinel", "Jarvis!", draft, "öffne TestSentinel", "Stopp!",
                                  access=False, speak="ack")
        self.assertEqual([e["draft"] for e in self.events if "draft" in e], [draft])
        self.assertEqual((final["requests"], final["applied"], final["full_access"]), (1, 0, False))
        self.say.assert_awaited_once()
        self.assertEqual(self.say.await_args.args[0], "Ja, Sir.")
        self.foreground.assert_not_called()
        self.desktop.assert_not_called()
        self.execute.assert_not_called()

    async def test_reply_for_draft_is_once_and_omits_contents(self):
        await self.listen("Jarvis", "Lies TestSentinel", "Hintergrund", "Stopp!",
                          access=False, speak="replies")
        self.assertEqual(self.say.await_args_list[0].args[0], "Ja, Sir.")
        self.assertEqual(self.say.await_count, 2)
        self.assertNotIn("Sentinel", self.say.await_args_list[1].args[0])

    async def test_even_with_access_stop_interrupts_idle_listening_without_reading_screen(self):
        cancelled = asyncio.Event()

        async def hold():
            self.worker.inbox.submit("stop")
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        final = await self.listen(dictate.DictationError("dictation_timeout"), hold, reason="user_stop")
        self.assertTrue(cancelled.is_set())
        self.assertEqual((final["outcome"], final["requests"]), ("stopped", 0))
        self.assertTrue(any(e["mic"] for e in self.events))
        self.foreground.assert_not_called()
        self.desktop.assert_not_called()

    async def test_escape_wins_even_if_recognition_finishes_in_the_same_turn(self):
        async def stop():
            dictate._mic_status.get()[0]("speech")
            self.worker.inbox.stop("manual_stop")
            return "Jarvis, öffne TestSentinel"

        final = await self.listen(stop, reason="manual_stop")
        self.assertEqual((final["outcome"], final["requests"]), ("stopped", 0))
        self.desktop.assert_not_called()
        self.execute.assert_not_called()

    async def test_unexpected_recognizer_failure_clears_armed_turn_without_disclosing_details(self):
        final = await self.listen("Jarvis", RuntimeError("DeviceSentinel"), reason="listener_unavailable")
        self.assertEqual((final["outcome"], final["requests"], final["applied"]), ("error", 0, 0))
        self.desktop.assert_not_called()
        self.execute.assert_not_called()

    async def test_stdio_cannot_inject_a_command_even_with_full_access(self):
        with patch.object(sys, "platform", "win32"):
            opts = cli.arguments(["--mic", "--stdio", *GRANT])
        listener = live_listener.Listener(opts, self.events.append)
        read = Mock(side_effect=[b'{"op":"ask","text":"SkyUse, open TestSentinel"}\n', b""])

        def thread(*, target, args, **kw):
            return SimpleNamespace(start=lambda: target(*args))

        with patch.object(live_listener, "threading", Thread=thread), \
                patch.object(live_listener, "sys", stdin=Mock(fileno=Mock(return_value=123))), \
                patch.object(companion_live, "os", read=read):
            final = await asyncio.wait_for(listener.run(), 2)
        self.assertEqual((final["reason"], final["requests"], final["applied"]), ("invalid_request", 0, 0))
        self.assertNotIn("Sentinel", str(self.events + [final]))
        self.assertIsNone(listener.inbox.notify)
        self.read.assert_not_awaited()
        self.desktop.assert_not_called()
        self.execute.assert_not_called()

    async def test_rejected_speech_stays_local_and_does_not_end_the_session(self):
        final = await self.listen("Öffne TestSentinel", "Jarvis, was steht auf dem Bildschirm?",
                                  "Jarvis, tippe HalloSentinel in das Textfeld", "Stopp")
        self.assertEqual((final["requests"], final["applied"]), (2, 0))
        self.assertEqual(sum(e["status"] == "needs_input" for e in self.events), 2)
        self.desktop.assert_not_called()
        self.execute.assert_not_called()

    async def test_granted_local_commands_apply_once_to_the_exact_window_and_close_between_turns(self):
        final = await self.listen("Jarvis, gib folgenden Text ein: „TextSentinel“",
                                  "Jarvis, klicke auf WeiterSentinel", "Stopp")
        self.assertEqual((final["requests"], final["applied"]), (2, 2))
        self.assertTrue(final["check_effect_before_retry"])
        self.assertFalse(final["effect_unknown"])
        starts = self.source.calls("skyuse_start")
        self.assertEqual(len(starts), 2)
        for call in starts:
            self.assertEqual((call["window"], call["access"], call["activate"]), (FIRST, "control", False))
        first, second = self.source.calls("skyuse_run")
        self.assertTrue(first["apply"] and second["apply"])
        self.assertEqual(first["plan"], [dict(action="type", text="TextSentinel")])
        self.assertEqual(second["plan"], [dict(action="click", via="ocr", region=[0, 0, 610, 325],
                                              target="WeiterSentinel")])
        self.assertEqual(len(self.source.calls("skyuse_stop")), 2)
        self.execute.assert_not_called()

    async def test_optional_choice_may_veto_but_cannot_supply_an_app_or_grant(self):
        check = AsyncMock(side_effect=[False, TimeoutError, True])
        service = Mock(confirms_app=check)
        self.execute.return_value = dict(applied=True, verified=True, check_effect_before_retry=False,
                                         reason="window_focused")
        with patch.dict(sys.modules, {"skyuse_decision_bridge": SimpleNamespace(SkyUseDecider=lambda: service)}):
            final = await self.listen("Jarvis, öffne TestSentinel", "Jarvis, wechsle zu HiddenNotes",
                                      "Jarvis", "Öffne Outlook.", "Stopp", decider="skyuse")
        self.assertEqual(check.await_count, 3)
        self.assertEqual(check.await_args.args, ("Öffne [APP]", "open_app"))
        for name in ("TestSentinel", "HiddenNotes", "Outlook"):
            self.assertNotIn(name, repr(check.await_args_list))
        self.assertEqual(final["applied"], 1)
        self.execute.assert_called_once()
        self.assertEqual(self.execute.call_args.args[0].target, "Outlook")
        self.assertTrue(any(e.get("reason") == "app_check_unclear" for e in self.events))
        self.assertTrue(any(e.get("reason") == "app_check_unavailable" for e in self.events))

    async def test_app_command_uses_foreground_of_command_not_earlier_wake_phrase(self):
        self.foreground.side_effect = [SECOND, FIRST, FIRST]
        self.execute.return_value = dict(applied=True, verified=True, check_effect_before_retry=False,
                                         reason="window_focused")
        final = await self.listen("Jarvis", "Öffne TestSentinel", "Stopp")
        self.assertEqual(final["applied"], 1)
        self.execute.assert_called_once()
        command, desktop = self.execute.call_args.args
        self.assertEqual((command.kind, command.target), ("open_app", "TestSentinel"))
        self.assertIs(desktop, self.source)
        self.assertIs(self.execute.call_args.kwargs["full_access"], True)
        self.assertEqual(len(self.source.calls("skyuse_stop")), 1)

    async def test_unverified_launch_does_not_turn_later_rejection_into_a_fatal_error(self):
        self.execute.return_value = dict(applied=True, verified=False, check_effect_before_retry=True,
                                         reason="app_requested")
        final = await self.listen("Jarvis, öffne TestSentinel", "Jarvis, was steht auf dem Bildschirm?", "Stopp")
        self.assertEqual((final["requests"], final["applied"]), (2, 1))
        self.assertTrue(final["effect_unknown"] and final["check_effect_before_retry"])
        self.assertIn("unverified", [e["status"] for e in self.events])
        self.assertIn("needs_input", [e["status"] for e in self.events])
        self.execute.assert_called_once()
        self.assertEqual(len(self.source.calls("skyuse_stop")), 1)

    async def test_focus_changed_during_transcription_refuses_both_command_paths(self):
        self.foreground.return_value = SECOND
        final = await self.listen("Jarvis, öffne TestSentinel", "Jarvis, drücke Tabulator", "Stopp")
        self.assertEqual((final["requests"], final["applied"]), (2, 0))
        self.assertEqual(sum(e.get("reason") == "target_not_in_foreground" for e in self.events), 2)
        self.assertFalse(self.source.calls("skyuse_start") or self.source.calls("skyuse_run"))
        self.execute.assert_not_called()

    async def test_focus_lost_after_opening_releases_session_before_any_input(self):
        self.source.state["foreground"] = False
        final = await self.listen("Jarvis, drücke Tabulator", "Stopp")
        self.assertFalse(final["check_effect_before_retry"])
        self.assertIn("target_not_in_foreground", [e.get("reason") for e in self.events])
        self.assertFalse(self.source.calls("skyuse_run"))
        self.assertEqual(len(self.source.calls("skyuse_stop")), 1)

    async def test_stop_during_native_action_interrupts_only_own_session_without_retry(self):
        self.source.session.event = object()

        def invoke(name, **kwargs):
            if name == "skyuse_run":
                self.worker.inbox.submit("stop")
                return {"requires_user_resume": True, "check_effect_before_retry": True}
            return self.source._invoke(name, **kwargs)

        self.source.invoke.side_effect = invoke
        final = await self.listen("Jarvis, drücke Tabulator", reason="user_stop")
        self.assertTrue(final["check_effect_before_retry"] and final["effect_unknown"])
        self.native.SetEvent.assert_called_once_with(self.source.session.event)
        self.assertEqual(len(self.source.calls("skyuse_run")), 1)
        self.assertEqual(len(self.source.calls("skyuse_stop")), 1)
        self.read.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
