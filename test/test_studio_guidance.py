"""Offline Studio language, practice and Live tests. No real user profile or desktop."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_studio as studio
from skydive_pipeline import studio_commands as spec, studio_i18n as i18n, studio_process as proc

if studio.tk:
    from skydive_pipeline.studio_live import live_plan

WINDOW = {"window": "123.456", "app": "Example", "bounds": [10, 10, 960, 600]}
REGION = (120, 100, 520, 400)
DISPLAY = sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1"


@contextmanager
def english():
    original = i18n.language()
    try:
        i18n.set_language("en")
        yield
    finally:
        i18n.set_language(original)


class LanguageTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(sys, "platform", "linux"))
        self.enterContext(patch.dict(os.environ, {"XDG_STATE_HOME": str(root), "LC_ALL": "de_DE.UTF-8"}))
        self.path = root / "SkyUse/studio-language.json"

    def test_explicit_choice_is_the_only_disk_write(self):
        self.assertEqual(i18n.load_language(), "de")
        self.assertFalse(self.path.exists())
        with patch.dict(os.environ, {"LC_ALL": "fr_FR.UTF-8"}):
            self.assertEqual(i18n.load_language(), "fr")
        with patch.dict(os.environ, {"LC_ALL": "sv_SE.UTF-8"}):
            self.assertEqual(i18n.load_language(), "en")
        self.assertTrue(i18n.set_language("en", persist=True))
        self.assertEqual(json.loads(self.path.read_bytes()), {"language": "en"})
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        i18n.set_language("de")
        self.assertEqual(i18n.load_language(), "en")
        self.assertTrue(i18n.set_language("de", persist=True))
        self.assertEqual(i18n.load_language(), "de")
        with self.assertRaises(ValueError):
            i18n.set_language("unknown", persist=True)

    def test_italian_regional_variants_and_explicit_choice(self):
        with patch("ctypes.WinDLL", create=True) as dll, patch.object(sys, "platform", "win32"):
            for langid in (0x0410, 0x0810):  # Italian (Italy and Switzerland)
                dll.return_value.GetUserDefaultUILanguage.return_value = langid
                self.assertEqual(i18n.system_language(), "it")
        for value in ("it_IT.UTF-8", "it-CH"):
            with patch.dict(os.environ, {"LC_ALL": value}):
                self.assertEqual(i18n.load_language(), "it")
        self.assertFalse(self.path.exists())
        self.assertTrue(i18n.set_language("it", persist=True))
        i18n.set_language("en")
        self.assertEqual(i18n.load_language(), "it")

    @unittest.skipUnless(studio.tk, "Tk unavailable")
    def test_italian_menu_switch_preserves_draft_and_respects_active_job(self):
        i18n.set_language("it")
        app = Mock(job=None, page="task", nav={}, mode_buttons={}, language_buttons=[Mock()], _languages=None)
        app.change_language.side_effect = lambda code: studio.Studio.change_language(app, code)
        app.render.side_effect = lambda: studio.Studio.render(app)
        app.reconnect.face.measure.return_value = 84
        app.d.side_effect = lambda pixels: pixels * 2
        app.panel.winfo_children.return_value = []
        draft = 'Apri Sky Notes\nClicca su "Avanti"'
        app.editor.get.return_value = draft
        with patch.object(studio.tk, "Menu") as menu:
            studio.Studio.language_menu(app)
        items = [call.kwargs for call in menu.return_value.add_command.call_args_list]
        selected = menu.return_value.tk_popup.call_args.args[2]
        self.assertEqual(items[selected]["label"], "✓  Italiano")
        switch = next(item["command"] for item in items if item["label"].strip() == "English")
        app.job = object()
        switch()
        self.assertEqual(i18n.language(), "it")
        app.render.assert_not_called()
        app.job = None
        switch()
        self.assertEqual(i18n.language(), "en")
        self.assertEqual(app.draft, draft)
        app.reconnect.face.measure.assert_called_once_with(i18n.tr("Verbindung"))
        app.reconnect.configure.assert_called_once_with(width=124)
        app.task_page.assert_called_once_with()

    def test_invalid_or_unsafe_files_are_never_followed(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"{" * 200)
        self.assertEqual(i18n.load_language(), "de")
        self.assertFalse(i18n.set_language("en", persist=True))
        self.assertEqual(i18n.language(), "en")
        self.assertEqual(self.path.read_bytes(), b"{" * 200)
        with patch.dict(os.environ, {"XDG_STATE_HOME": "relative"}):
            self.assertFalse(i18n.set_language("en", persist=True))
        self.path.write_bytes(b"not-json")
        self.assertEqual(i18n.load_language(), "de")

    def test_scope_and_external_provider_consent_in_english(self):
        with english():
            self.assertEqual(i18n.tr("Spitznamen"), "Nicknames")
            self.assertIn("image", studio.decision_note({"state": "ready", "capabilities": ["image"]}))
            direct = spec.Task(app="Aufgabe", window=WINDOW["window"], size=(960, 600),
                               region=REGION, text='Click "Lernmodus".', success_label="Verbindung")
            plan = direct.plan(enabled=False, platform="win32")
            self.assertIn("Only Aufgabe", plan.disclosure)
            self.assertIn("Verbindung", plan.disclosure)
            self.assertIn('Click "Lernmodus".', plan.args)
            self.assertIn("no mouse", plan.disclosure)
            hosted = spec.Task(engine=spec.FREEFALL, provider="openai:demo", source=spec.MIC,
                               stt="external:speech", mode=spec.LIVE).plan(enabled=True, platform="win32")
            for word in ("external", "audio", "microphone", "entire", "terminal"):
                self.assertIn(word, hosted.disclosure.lower())
            with self.assertRaisesRegex(ValueError, "window"):
                spec.validate_region((0,0,960,600), (960,600))


@unittest.skipUnless(studio.tk, "Tk unavailable")
class LivePolicyTests(unittest.TestCase):
    def plan(self, **args):
        data = dict(platform="win32", companion={}, window=WINDOW, size=(960,600), region=REGION)
        data.update(args)
        return live_plan(**data)

    def test_questions_only_offer_local_guidance_even_with_prior_control_settings(self):
        from skydive_pipeline.studio_live import live_request
        with english():
            for text in ('Full access. Where is "Save"?', 'Wo ist Speichern?', 'Is Saved visible?'):
                with self.subTest(text=text):
                    self.assertEqual(live_request(text), (False, text))
                    plan = self.plan(text=text, full_access=True, activate=True, apply=True,
                                     provider="vllm:test", decider="skyuse", watch="Check the target")
                    for flag in ("--apply", "--full-access", "--provider", "--watch", "--activate", "--report-owner"):
                        self.assertNotIn(flag, plan.args)
                    self.assertEqual(plan.args[plan.args.index("--decider") + 1], "local")
                    self.assertIn("Guidance only", plan.disclosure)
                    self.assertIn(text, plan.args)
            self.assertEqual(live_request('Full access. Type "hello"'), (True, 'Type "hello"'))

    def test_personal_wake_never_enables_a_microphone_or_applies_input_by_itself(self):
        from skydive_pipeline.live_voice import Voice
        from skyuse_live import arguments
        with english():
            with self.assertRaises(ValueError):
                self.plan(personal=True)
            plan = self.plan(companion={"enabled": True, "local_stt": True},
                             mic=True, personal=True, stt="parakeet:v3", voice=Voice(
                                 word="Aurora", answer="I'm listening.", alternate="Aurorra"))
            opts = arguments(plan.args[1:])
            self.assertTrue(opts.mic and opts.personal_wake)
            self.assertFalse(opts.wake_alternate or opts.activate or opts.apply)
            self.assertIn("Quick wake", plan.disclosure)
            self.assertIn("Aurora", plan.disclosure)
            self.assertIn("I'm listening.", plan.disclosure)
            self.assertNotIn("Aurorra", plan.disclosure)

    def test_guide_has_no_input_focus_or_mic_permissions(self):
        with english():
            plan = self.plan()
            self.assertEqual(plan.args[:3], ("live", "--window", "123.456"))
            for flag in ("--share-window", "--stdio", "--lang", "en"):
                self.assertIn(flag, plan.args)
            for flag in ("--report-owner", "--activate", "--apply", "--mic", "--watch", "--allow-hosted"):
                self.assertNotIn(flag, plan.args)
            self.assertIn("Guidance only", plan.disclosure)

    def test_followup_scope_and_explicit_loopback_only(self):
        with english():
            plan = self.plan(companion={"enabled": True, "local_stt": True},
                             text='Show "Save"', activate=True, apply=True, watch="Check the target",
                             mic=True, stt=spec.BUNDLED_STT[0], provider="vllm:example", decider="skyuse")
            for flag in ("--report-owner", "--activate", "--apply", "--mic", "--stt", "--watch"):
                self.assertIn(flag, plan.args)
            for note in ("follow-ups", "microphone", "focused field", "images", "Check the target", "vllm:example"):
                self.assertIn(note, plan.disclosure)
            self.assertIn("captures the", plan.disclosure)
            if DISPLAY:
                from skyuse_live import arguments
                parsed = arguments(plan.args[1:])
                self.assertEqual((parsed.lang, parsed.window, parsed.region), ("en", "123.456", list(REGION)))
                self.assertTrue(parsed.report_owner and parsed.stdio and parsed.apply and parsed.mic)
            self.assertNotIn("--report-owner", self.plan(platform="darwin", activate=True).args)
            for invalid in ({"mic": True}, {"mic": True, "stt": "openai:other"},
                            {"decider": "skyuse:other"}, {"provider": "openai:other"},
                            {"provider": "vllm:"}, {"provider": "vllm::name"},
                            {"provider": "vllm:https://example.invalid"},
                            {"text": "line\nbreak"}, {"watch": "x"*251}, {"window": {}},
                            {"region": (0,0,960,600)}, {"region": (950,590,20,20)}):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    self.plan(**invalid)
            with patch.dict(os.environ, {"WAYLAND_DISPLAY":"wayland-0"}), self.assertRaises(ValueError):
                self.plan(platform="linux")


@unittest.skipUnless(DISPLAY, "Use an isolated Xvfb container only")
class PracticeTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("de")
        self.root = studio.tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc:self.errors.append(exc)
        self.runner = Mock(side_effect=AssertionError("Practice must not start a child"))
        self.app = studio.Studio(self.root, platform="win32", auto_status=False, runner=self.runner)
        self.root.update()

    def tearDown(self):
        self.assertFalse(self.errors, self.errors)

    def test_open_listening_from_shortcut_does_not_restore_grants(self):
        fresh = studio.tk.Toplevel(self.root)
        self.addCleanup(fresh.destroy)
        s = studio.Studio(fresh, runner=self.runner, auto_status=False, open_live=True, open_listen=True)
        self.root.update()
        self.assertEqual(s.page, "listen")
        self.assertFalse(any(flag.get() for flag in (s.live.mic, s.live.apply, s.listener.full)))
        self.assertIsNone(s.listener.bar)
        self.runner.assert_not_called()

    def test_task_grant_goes_to_review_without_start_or_mic(self):
        app = self.app
        app.bind_window(WINDOW, (960,600), REGION)
        app.editor.insert("1.0", "Du hast Vollzugriff, öffne Outlook")
        app.ask = Mock(return_value=True)
        app.start()
        self.root.update()
        self.assertEqual(app.page, "live")
        self.assertTrue(app.live.full.get() and app.live.activate.get() and app.live.apply.get())
        self.assertEqual(app.live.text.get(), "öffne Outlook")
        self.assertEqual(app.live.region, (0,0,960,600))
        self.assertFalse(app.live.mic.get())
        app.ask.return_value = False
        app.live.submit()
        self.assertIn("Vollzugriff", app.ask.call_args.args[1])
        self.runner.assert_not_called()
        app.go("task")
        self.assertFalse(app.live.full.get())
        self.assertEqual(app.editor.get("1.0","end-1c"), "Du hast Vollzugriff, öffne Outlook")

    def test_picking_desktop_from_task_requires_live_review(self):
        app = self.app
        app.editor.insert("1.0", 'Zeige „Speichern“')
        app.live.text.set("Vorhandener Text")
        app.ask = Mock(return_value=False)
        app.open_live_button.invoke()
        self.assertEqual(app.page, "task")
        self.assertEqual(app.live.text.get(), "Vorhandener Text")
        screen = dict(window="desktop-1234567890abcdef", app="Desktop", kind="desktop",
                      bounds=[0,0,3840,2160])
        app.ask.return_value = True
        app.bind_window(screen, (3840,2160), (0,0,3840,2160))
        self.root.update()
        self.assertEqual(app.page, "live")
        self.assertEqual(app.live.window, screen)
        self.assertEqual(app.live.text.get(), 'Zeige „Speichern“')
        self.assertFalse(any(x.get() for x in (app.live.mic, app.live.apply, app.live.full)))
        self.assertFalse(app.target)
        self.runner.assert_not_called()

    def test_live_button_repaints_while_native_confirmation_owns_focus(self):
        self.app.go("live")
        call = self.root.tk.call
        dialog = ".__tk__messagebox"
        # Native dialogs create Tcl widgets that Tkinter cannot look up.
        call("toplevel", dialog)
        call("button", dialog + ".yes")
        call("pack", dialog + ".yes")
        self.root.update()
        call("focus", "-force", dialog + ".yes")
        self.root.update()
        self.assertEqual(str(call("focus")), dialog + ".yes")
        self.app.live.action.draw()
        call("destroy", dialog)
        self.root.update()
        self.runner.assert_not_called()

    def test_live_startup_page_restores_no_window_or_session_permissions(self):
        from skydive_pipeline import companion_preferences
        path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=str(path)))
        self.app.go("live")
        live = self.app.live
        live.bind(WINDOW, (960, 600), REGION)
        live.mic.set(True)
        live.apply.set(True)
        live.activate.set(True)
        live.text.set("Only visible this time")
        self.root.update()
        self.assertTrue(live.startup.winfo_ismapped())
        self.assertLessEqual(live.startup.winfo_y() + live.startup.winfo_height(), live.startup.master.winfo_height())
        live.startup.invoke()
        self.assertTrue(companion_preferences.open_live_page())
        fresh = studio.tk.Toplevel(self.root)
        self.addCleanup(fresh.destroy)
        app = studio.Studio(fresh, runner=self.runner, auto_status=False,
                            open_live=companion_preferences.open_live_page())
        self.assertEqual(app.page, "live")
        self.assertEqual((app.live.window, app.live.region, app.live.text.get()), ({}, (), ""))
        self.assertFalse(any(flag.get() for flag in (app.live.mic, app.live.apply, app.live.activate)))
        self.assertTrue(app.live.open_live.get())
        self.assertIsNone(app.job)
        app.live.startup.invoke()
        self.assertFalse(companion_preferences.open_live_page())
        self.runner.assert_not_called()

    def test_six_interactive_lessons_do_not_control_devices_or_import_grants(self):
        s, lesson = self.app, self.app.tutorial
        s.editor.insert("1.0", "Existing draft")
        s.hosted.set(True)
        s.activate.set(True)
        s.go("tutorial")
        lesson.next.invoke()
        self.assertEqual(lesson.step, 0)
        lesson.answer.set("Open something else")
        lesson.verify()
        self.assertFalse(lesson.next.enabled)
        lesson.fill()
        s.primary()
        self.assertTrue(lesson.next.enabled)
        lesson.next.invoke()
        lesson.check_button.invoke()
        self.root.update()
        lesson.picker.tree.selection_set("1")
        self.root.update()
        lesson.picker.use_button.invoke()
        self.assertFalse(lesson.next.enabled)
        lesson.check_button.invoke()
        self.root.update()
        lesson.picker.tree.selection_set("0")
        self.root.update()
        lesson.picker.use_button.invoke()
        self.assertTrue(lesson.next.enabled)
        self.assertFalse(s.target)
        lesson.next.invoke()
        lesson.answer.set("Click")
        lesson.verify()
        self.assertFalse(lesson.next.enabled)
        lesson.fill()
        lesson.verify()
        lesson.next.invoke()
        lesson.choose(1)
        self.assertFalse(lesson.next.enabled)
        lesson.choose(0)
        lesson.next.invoke()
        lesson.choose(2)
        self.assertFalse(lesson.next.enabled)
        lesson.choose(1)
        lesson.next.invoke()
        s.stop()
        self.assertFalse(lesson.solved)
        lesson.check_button.invoke()
        self.assertTrue(lesson.simulating)
        s.stop()
        self.assertTrue(lesson.solved)
        lesson.next.invoke()
        self.root.update()
        self.assertEqual(lesson.step, 6)
        lesson.next.invoke()
        self.assertEqual((s.page,s.mode,s.source), ("task",spec.DRY,spec.TEXT))
        self.assertEqual(s.editor.get("1.0","end-1c"), "Existing draft")
        self.assertFalse(s.target or s.hosted.get() or s.activate.get())
        self.runner.assert_not_called()

    def test_language_switch_updates_nav_dialogues_and_preserves_task(self):
        s = self.app
        s.editor.insert("1.0", "Spitznamen")
        with patch.object(studio, "set_language", side_effect=lambda lang, **_: i18n.set_language(lang)) as store:
            s.change_language("en")
            store.assert_called_once_with("en",persist=True)
            self.assertEqual(s.title["text"], "New task")
            self.assertEqual(s.keys, "Ctrl")
            self.assertEqual(s.editor.get("1.0", "end-1c"), "Spitznamen")
            self.assertEqual(s.nav["memory"].text, "Memory")
            s.change_language("it")
            self.assertEqual(s.language_buttons[0].text, "Italiano   ▾")
            self.assertEqual(s.abort.text, "Interrompi")
            self.assertEqual(s.editor.get("1.0", "end-1c"), "Spitznamen")
            s.change_language("en")
            s.go("tutorial")
            s.tutorial.fill()
            self.assertEqual(s.tutorial.answer.get(), "Open Sky Notes")
            s.tutorial.verify()
            s.tutorial.next.invoke()
            s.tutorial.open_picker()
            self.root.update()
            self.assertIn("Window", s.tutorial.picker.top.title())
            s.tutorial.picker.top.destroy()
            s.change_language("de")
            self.assertEqual(s.tutorial.step, 1)
            self.assertEqual(s.title["text"], "SkyUse ausprobieren")
        self.runner.assert_not_called()

    def test_live_window_approval_followup_and_stop(self):
        s, live = self.app, self.app.live
        s.go("live")
        live.bind(WINDOW,(960,600),REGION)
        live.activate.set(True)
        live.apply.set(True)
        live.text.set('Show "Save"')
        s.ask = Mock(return_value=False)
        live.submit()
        self.runner.assert_not_called()
        s.ask.return_value = True
        job = Mock(terminal=False,tty=None,stopping=False,events=queue.SimpleQueue())
        s.runner = Mock(return_value=job)
        live.submit()
        self.assertIn("--report-owner",s.runner.call_args.args[0])
        self.assertFalse(live.action.enabled)
        live.receive('{"event":"live","status":"activating","owner":235}\n')
        job.grant_focus.assert_called_once_with(235)
        live.receive('{"event":"live","status":"rea')
        live.receive('dy","frames":3,"origin":"session"}\n')
        self.assertTrue(live.action.enabled)
        live.text.set('Show "Next"')
        s.primary()
        s.primary()
        job.followup.assert_called_once_with('Show "Next"')
        s.stop()
        job.stop.assert_called_once()
        job.stopping = True
        job.events.put(("done",130))
        end = time.monotonic() + 2
        while s.job and time.monotonic() < end:
            self.root.update()
            time.sleep(.01)
        self.assertIsNone(s.job)
        self.assertFalse(live.activate.get() or live.apply.get() or live.mic.get() or live.watch)
        self.assertFalse(s.target)

    def test_live_error_summary_is_localized_and_permissions_reset(self):
        s, live = self.app, self.app.live
        s.go("live")
        live.bind(WINDOW,(960,600),REGION)
        live.watch = "Check next step"
        s.ask = Mock(return_value=True)
        job = Mock(terminal=False,tty=None,stopping=False,events=queue.SimpleQueue())
        s.runner = Mock(return_value=job)
        live.submit()
        job.events.put(("out", json.dumps(dict(event="live", status="error", reason="local_vision_required",
                                                frames=5, requests=0, applied=0)) + "\n"))
        job.events.put(("done",1))
        end = time.monotonic() + 2
        while s.job and time.monotonic() < end:
            self.root.update()
            time.sleep(.01)
        self.assertIn("Bilddienst",s.status["text"])
        self.assertIn("Bilder 5",live.counters["text"])
        self.assertFalse(live.watch)

    def test_live_json_channel_uses_owned_child_and_cooperative_stop(self):
        script = ("import sys, json\n"
                  "for line in sys.stdin:\n"
                  " item=json.loads(line)\n"
                  " print(item['op'], item.get('text',''), flush=True)\n"
                  " if item['op']=='stop': break\n")
        with patch.object(proc, "command", return_value=[sys.executable, "-I", "-B", "-c", script]):
            job = proc.Runner(["live","--stdio","--activate","--report-owner"])
        try:
            with patch("skydive_pipeline.session_end.allow_focus") as grant:
                self.assertFalse(job.grant_focus(-1))
                self.assertTrue(job.grant_focus(27))
                grant.assert_called_once_with(job.proc,27)
            self.assertIn("activate",job.events.get(timeout=3)[1])
            with self.assertRaises(ValueError):
                job.followup("a\nb")
            job.followup('Zeige „Weiter“')
            self.assertIn("ask Zeige „Weiter“",job.events.get(timeout=3)[1])
            job.stop()
            self.assertIn("stop",job.events.get(timeout=3)[1])
            self.assertEqual(job.events.get(timeout=3), ("done",0))
        finally:
            job.stop()



def _practice_in(code):
    def check(self):
        with patch.object(studio, "set_language", side_effect=lambda lang, **_: i18n.set_language(lang)):
            self.app.change_language(code)
            self.root.update()
            self.assertEqual(i18n.language(), code)
            self.test_six_interactive_lessons_do_not_control_devices_or_import_grants()
    return check


for locale in i18n.LANGUAGES.keys() - {"de"}:
    setattr(PracticeTests, "test_tutorial_" + locale, _practice_in(locale))


if __name__ == "__main__":
    unittest.main()
