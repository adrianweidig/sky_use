"""Offline Studio contracts. Set SKYUSE_STUDIO_TEST_DISPLAY=1 only inside a dedicated Xvfb."""
from __future__ import annotations

from dataclasses import replace
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import skyuse_studio as studio
import skyuse_windows as window_cli
from skydive_pipeline import studio_commands as spec, studio_process as proc


CROP = spec.Task(text="scroll down", window="13.284", app="Example",
                 size=(640,480),region=(0,12,320,200))
SCREEN = spec.Task(engine=spec.FREEFALL,text="Describe the toolbar",provider="vllm:example")
ITEM = dict(id="0123456789abcdef",name="Test Editor",score=100,launchable=True)
INDEX = dict(enabled=True,apps=4,launchable=3,updated_at="2026-03-04T05:06:07+00:00",warnings=[])
WINDOW = dict(window="13.284",app="Editor.exe",bounds=[0,0,640,480],active=False)


class CommandTests(unittest.TestCase):
    def test_only_simple_opening_requests_can_prefill_app_search(self):
        for value in ("Öffne „Mein Editor“.", "Bitte starte Mein Editor", "Open Mein Editor.",
                      "Please launch Mein Editor", "oeffne bitte Mein Editor"):
            self.assertEqual(spec.application_search(value), "Mein Editor")
        for value in ("Öffne", "Starte https://example.com", "Open test.txt and read it",
                      "Öffne Fenster und klicke", "start cmd /c other", "open --new", "Open editor\nEnter"):
            self.assertIsNone(spec.application_search(value))

    def plan(self, task=CROP, platform="win32", **fields):
        return replace(task,**fields).plan(enabled=True,platform=platform)

    def test_isolated_argv_and_no_control_without_consent(self):
        plan = self.plan()
        self.assertEqual(plan.args,("pilot","--window","13.284","--region","0","12","320","200",
                                    "--text","scroll down","--decider","local"))
        argv = spec.command(plan.args)
        self.assertEqual(argv[1:5],["-I","-B","-X","utf8"])
        self.assertEqual(Path(argv[5]).name,"skyuse_companion.py")
        self.assertEqual(argv[6:],list(plan.args))
        self.assertIn("320 × 200",plan.disclosure)
        self.assertFalse(plan.interactive)
        # Scrolling is supported by the model-free command parser.
        local_scroll = CROP.plan(enabled=False, platform="win32")
        self.assertIn("kein Modelldienst", local_scroll.disclosure)
        with self.assertRaises(ValueError):
            replace(CROP, text="Describe this window").plan(enabled=False, platform="win32")
        core = replace(CROP,text="Drücke „Tab“").plan(enabled=False,platform="win32")
        self.assertIn("kein Modelldienst",core.disclosure)
        with self.assertRaises(ValueError):
            replace(CROP,text="Drücke „Tab“",provider="ollama:model").plan(enabled=False,platform="win32")
        # Input is one argument even when it contains shell metacharacters.
        text = 'type "A & B; note --live"'
        self.assertIn(text,self.plan(text=text).args)
        for value in ("--live", "--allow-hosted", "-v", "\0", "", "a"*1025):
            with self.subTest(value=value[:10]), self.assertRaises(ValueError):
                self.plan(text=value)

    def test_crop_and_platform_guards(self):
        with patch.dict(os.environ,{"XDG_SESSION_TYPE":"x11","WAYLAND_DISPLAY":""}):
            for platform in ("win32","darwin","linux"):
                self.assertIn("--activate",self.plan(platform=platform,activate=True).args)
        with patch.dict(os.environ,{"WAYLAND_DISPLAY":"wayland-0"}), self.assertRaises(ValueError):
            self.plan(platform="linux")
        for value in ("1.-1","22.0","0.20","1","--live","123.45\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.plan(window=value)
        for value in ((0,0,640,480),(0,0,7,30),(-1,4,50,50),(20,0,636,200),(0,True,20,20),(0,0,8)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.plan(region=value)
        with self.assertRaises(ValueError):
            self.plan(size=(4096,2160),region=(0,0,3000,2000))
        _,_,w,h = spec.center_region((8192,4096))
        self.assertLessEqual(w*h,4_000_000)

    def test_exact_pilot_goal_is_optional_and_scoped(self):
        phrase = "Alle Eingaben übernommen"
        plan = self.plan(success_label=phrase)
        self.assertIn(phrase,plan.disclosure)
        self.assertEqual(plan.args[plan.args.index("--success-label")+1],phrase)
        self.assertNotIn("--success-label",self.plan(success_label="  ").args)
        self.assertNotIn("--success-label",self.plan(SCREEN,success_label=phrase).args)
        self.assertIn("X"*120,self.plan(success_label="X"*120).args)
        for value in ("X"*121,"line\nline","--live"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.plan(success_label=value)

    @unittest.skipIf(studio.tk is None,"Result styles require Tk")
    def test_goal_observation_is_separate_from_execution(self):
        result = dict(outcome="completed",verified=False)
        self.assertIn("Trockenlauf beendet",studio.pilot_status(result,spec.DRY)[0])
        self.assertIn("nicht separat bestätigt",studio.pilot_status(result,spec.LIVE)[0])
        self.assertIn("Keine Eingaben",studio.pilot_status(dict(result,applied=0),spec.LIVE)[0])
        self.assertIn("bereits sichtbar",studio.pilot_status(dict(result,verified=True,applied=0),spec.LIVE)[0])
        self.assertIn("Erfolgszeile bestätigt",studio.pilot_status(dict(result,verified=True,applied=2),spec.LIVE)[0])
        self.assertIn("nicht erkannt",studio.pilot_status(dict(result,outcome="unverified"),spec.LIVE)[0])
        self.assertIn("Wirkung",studio.pilot_status(dict(result,effect_unknown=True),spec.LIVE)[0])

    def test_provider_permission_is_separate_from_activation_and_live(self):
        for fields in ({"provider":"openai:example"}, {"decider":"openai:example"}):
            # Exercise the provider with a task that actually needs a model.
            plan = self.plan(text="Describe this window", **fields)
            self.assertNotIn("--allow-hosted",plan.args)
            granted = self.plan(text="Describe this window",allow_hosted=True,**fields)
            self.assertIn("--allow-hosted",granted.args)
            self.assertIn("openai:example",granted.disclosure)
            self.assertNotIn("--live",granted.args)
            self.assertNotIn("--activate",granted.args)
        bounded = self.plan(decider="openai:example", allow_hosted=True)
        self.assertNotIn("--allow-hosted", bounded.args)
        self.assertNotIn("openai:example", bounded.args)
        local = self.plan(decider="skyuse",allow_hosted=True,mode=spec.LIVE)
        self.assertNotIn("--allow-hosted",local.args)
        self.assertIn("--live",local.args)
        for value in ("--provider","https://example.invalid","abc def","sk-placeholder","vendor:sk-placeholder"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.plan(provider=value)

    def test_whole_screen_microphone_and_wav_explicit(self):
        with self.assertRaises(ValueError):
            self.plan(SCREEN,platform="linux")
        with self.assertRaises(ValueError):
            self.plan(SCREEN,provider="")
        typed = self.plan(SCREEN)
        self.assertEqual(typed.args[:2],("freefall","run"))
        self.assertIn("--dry-run",typed.args)
        self.assertIn("--text",typed.args)
        self.assertIn("off",typed.args)
        self.assertIn("gesamten",typed.disclosure)
        live = self.plan(SCREEN,mode=spec.LIVE,source=spec.MIC,stt="openai:example")
        self.assertTrue(live.interactive)
        self.assertIn("--voice",live.args)
        self.assertIn("Audio",live.disclosure)
        self.assertIn("Terminal",live.disclosure)
        self.assertNotIn("--text",live.args)
        for flag in ("--yes","--yes-live","--no-confirm","--no-tap","--voice-file"):
            self.assertNotIn(flag,live.args)
        with tempfile.TemporaryDirectory() as work:
            wav = Path(work)/"test tone.wav"
            with self.assertRaises(ValueError):
                self.plan(SCREEN,source=spec.WAV,audio=str(wav))
            wav.touch()
            args = self.plan(SCREEN,source=spec.WAV,audio=str(wav)).args
            self.assertIn("--voice-file",args)
            self.assertNotIn("--voice",args)
            self.assertIn(str(wav.resolve()),args)

    def test_native_scope_and_dry_fixture(self):
        task = replace(SCREEN,engine=spec.NATIVE)
        plan = self.plan(task,platform="linux",mode=spec.BACKGROUND,private="Example",pipewire=True)
        self.assertTrue(plan.interactive)
        self.assertIn("--private",plan.args)
        self.assertIn("--pipewire",plan.args)
        self.assertNotIn("--yes",plan.args)
        self.assertNotIn("--pipewire",self.plan(task,pipewire=True).args)
        for fields in (dict(mode=spec.BACKGROUND), dict(source=spec.MIC), dict(mode=spec.LIVE), dict(platform="darwin")):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.plan(task,**fields)
        self.assertIn("Demo",self.plan(SCREEN,provider="fake:demo").disclosure)
        with self.assertRaises(ValueError):
            self.plan(SCREEN,provider="fake:demo",mode=spec.LIVE)

    def test_learning_has_no_execution_by_label(self):
        self.assertEqual(spec.open_action(ITEM),["learn","open",ITEM["id"],"--apply"])
        self.assertEqual(spec.remember_action(ITEM,"Notes"),["learn","remember",ITEM["id"],"Notes"])
        for item in ({},{**ITEM,"launchable":False},{**ITEM,"id":"--apply"},{**ITEM,"id":1234567890123456}):
            with self.subTest(item=item), self.assertRaises(ValueError):
                spec.open_action(item)
        for alias in ("--apply",";command","foo\nbar","a/b","x"*65):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                spec.remember_action(ITEM,alias)

    def test_matches_real_parsers_when_companion_is_installed(self):
        try:
            from freefall.cli import build_parser
            import skyuse_pilot
        except ModuleNotFoundError as exc:
            self.skipTest(f"Optional companion unavailable: {exc.name}")
        parser = build_parser()
        for source in (spec.TEXT,spec.MIC):
            args = parser.parse_args(self.plan(SCREEN,source=source).args[1:])
            self.assertEqual(args.voice,source==spec.MIC)
            self.assertFalse(args.live or args.no_confirm or args.yes_live)
        pilot = skyuse_pilot.arguments(self.plan(activate=True,success_label="Page two").args[1:])
        self.assertEqual(tuple(pilot.region),CROP.region)
        self.assertEqual(pilot.success_label,"Page two")
        self.assertTrue(pilot.activate)
        self.assertFalse(pilot.live or pilot.allow_hosted)
        if sys.platform in ("win32","linux"):
            from skyuse_native_client import _args
            native = _args(list(self.plan(SCREEN,engine=spec.NATIVE,private="Example").args[1:]))
            self.assertEqual(native.mode,spec.DRY)
            self.assertFalse(native.yes)


class AppWindowTests(unittest.TestCase):
    """Resolve real IDs in an isolated index. Never enumerate running applications."""
    def setUp(self):
        from skydive_pipeline import learning
        self.learning = learning
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(learning,"path",return_value=Path(tmp.name)/"apps.json"))
        self.window_match = self.enterContext(patch.object(learning.app_inventory,"matches_window",return_value=True))
        self.tool = Mock()
        self.enterContext(patch.dict(sys.modules,{"skytools":self.tool}))
        self.exe = dict(name="Test Editor", kind="windows_exe", target=r"C:\Example\Editor.exe",aliases=["Editor"])

    def index(self, *rows):
        with patch.object(self.learning.app_inventory,"inventory",return_value=(list(rows),[])):
            self.learning.scan()
        return self.learning.find(rows[0]["name"])["matches"][0]["id"]

    def request(self, *args):
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(window_cli.main(list(args)),0)
        return json.loads(output.getvalue())

    def test_exact_id_never_matches_document_titles_nicknames_or_substrings(self):
        key = self.index(self.exe)
        self.learning.remember(key,"Notes")
        self.tool.invoke.return_value = {"windows":[
            {**WINDOW,"title":"private title","path":self.exe["target"]},
            {**WINDOW,"window":"77.91","app":"EDITOR.EXE"},
            {**WINDOW,"app":"not-editor.exe","title":"Editor.exe"},
            {**WINDOW,"app":"Notes"}, {**WINDOW,"app":"Editor"},
            {**WINDOW,"bounds":[0,0,0,0]}]}
        result = self.request("--app-id",key)
        self.tool.invoke.assert_called_once_with("skyuse_windows",{"query":"","titles":False})
        self.assertEqual(result,{"matched_by":"local_app_index","windows":[WINDOW,
                         {**WINDOW,"window":"77.91","app":"EDITOR.EXE"}]})

    def test_missing_unsupported_or_colliding_entries_are_not_guesses(self):
        duplicate = dict(self.exe,name="Other",target=r"C:\Second\Editor.exe")
        key = self.index(self.exe,duplicate)
        self.assertEqual(self.request("--app-id",key),{"windows":[],"reason":"ambiguous"})
        item = self.index(dict(name="Store app",kind="installed",target="",aliases=[]))
        self.assertEqual(self.request("--app-id",key)["reason"],"index_changed")
        self.assertEqual(self.request("--app-id",item)["reason"],"no_binding")
        self.tool.invoke.assert_not_called()

    def test_windows_package_needs_the_registered_identity_and_never_uses_titles(self):
        package = "Example.Package_123456789abcd!App"
        key = self.index(dict(name="Example",kind="windows_aumid",target=package,aliases=[]))
        self.tool.invoke.return_value = {"windows":[dict(WINDOW,app="Host.exe",title=package)]}
        self.window_match.return_value = False
        self.assertEqual(self.request("--app-id",key)["reason"],"not_visible")
        self.window_match.assert_called_once_with(WINDOW["window"],"windows_aumid",package)
        self.window_match.return_value = True
        result = self.request("--app-id",key)
        self.assertEqual(result["windows"],[dict(WINDOW,app="Host.exe")])
        self.assertNotIn(package,json.dumps(result))

    def test_registered_mac_and_x11_names(self):
        for kind in ("linux_desktop","mac_bundle"):
            row = dict(name="Example app",kind=kind,target="/example/Test",aliases=["example-bin"])
            if kind=="linux_desktop":
                row["exec_id"] = "1"*64
            key = self.index(row)
            self.tool.invoke.return_value = {"windows":[dict(WINDOW,app="Example-bin")]}
            self.assertEqual(len(self.request("--app-id",key)["windows"]),1)
            self.tool.invoke.return_value = {"windows":[]}
            self.assertEqual(self.request("--app-id",key)["reason"],"not_visible")

    def test_filter_refuses_titles_and_query_but_plain_window_lookup_stays_available(self):
        for args in (["--app-id","--live"],["--app-id","Editor"],
                     ["--app-id",ITEM["id"],"--titles"],["Editor","--app-id",ITEM["id"]]):
            with self.subTest(args=args),redirect_stderr(StringIO()),self.assertRaises(SystemExit):
                window_cli.main(args)
        self.tool.invoke.assert_not_called()
        self.tool.invoke.return_value = {"windows":[]}
        self.request("Example")
        self.tool.invoke.assert_called_once_with("skyuse_windows",{"query":"Example","titles":False})


class ProcessTests(unittest.TestCase):
    def synthetic(self, script, interactive=False):
        argv = [sys.executable,"-I","-B","-X","utf8","-c",script]
        with patch.object(proc,"command",return_value=argv):
            return proc.Runner(["test"],interactive=interactive)

    def drain(self, job):
        output = ""
        while True:
            kind,value = job.events.get(timeout=9)
            if kind=="done":
                return value,output
            output += value

    def test_utf8_and_child_environment(self):
        script = ("import os; print('Größe'); print(os.environ['FREEFALL_CONFIRMATIONS']); "
                  "print(os.environ['FREEFALL_GROUNDER']==''); print(os.environ['FREEFALL_STT'])")
        job = self.synthetic(script)
        code,output = self.drain(job)
        self.assertEqual(code,0)
        self.assertEqual(output.splitlines(),["Größe","true","True","off"])

    def test_interrupt_reaches_synthetic_child_and_allows_release(self):
        script = ("import time\ntry:\n print('ready',flush=True)\n time.sleep(20)\n"
                  "except KeyboardInterrupt:\n print('released',flush=True)\n")
        job = self.synthetic(script)
        try:
            self.assertIn("ready",job.events.get(timeout=5)[1])
        finally:
            job.stop()
        _,output = self.drain(job)
        self.assertIn("released",output.splitlines())
        self.assertIsNotNone(job.proc.poll())

    def test_stop_reaches_owned_child_before_forced_termination(self):
        # Run the real launcher in an empty install with a harmless fixture worker.
        # Its cleanup exceeds subprocess.call's KeyboardInterrupt grace time.
        import hashlib
        import shutil
        import venv

        worker = ("import os,time\nassert 'SKYUSE_STUDIO_WRAPPER' not in os.environ\n"
                  "try:\n print('ready',flush=True)\n time.sleep(20)\n"
                  "except KeyboardInterrupt:\n time.sleep(.45)\n print('released',flush=True)\n")
        with tempfile.TemporaryDirectory() as work:
            scripts = Path(work)/"scripts"
            scripts.mkdir()
            shutil.copyfile(spec.COMPANION,scripts/spec.COMPANION.name)
            (scripts/"skyuse_pilot.py").write_text(worker,"utf-8")
            source = Path(work)/"vendor"/"freefall"
            source.mkdir(parents=True)
            (source/"pyproject.toml").write_text('[project]\nversion="1"',"utf-8")
            (source/"skyuse-runtime.json").write_bytes(b"{}")
            cfg = dict(format=1,enabled=True,snapshot=hashlib.sha256(b"{}").hexdigest(),venv="1"*16)
            companion = Path(work)/"companion"
            venv.EnvBuilder(with_pip=False).create(companion/cfg["venv"])
            (companion/"current.json").write_text(json.dumps(cfg),"utf-8")
            with patch.object(spec,"COMPANION",scripts/spec.COMPANION.name):
                job = proc.Runner(["pilot"])
            try:
                self.assertIn("ready",job.events.get(timeout=5)[1])
            finally:
                job.stop()
            _,output = self.drain(job)
            self.assertIn("released",output.splitlines())

    @unittest.skipIf(os.name=="nt","Windows uses a separate interactive console")
    def test_real_private_tty_and_no_preapproval(self):
        job = self.synthetic("import sys; assert sys.stdin.isatty(); print(input('confirm? '))",True)
        try:
            self.assertIn("confirm?",job.events.get(timeout=5)[1])
            self.assertIsNone(job.proc.poll())
            job.answer("n")
            self.assertEqual(self.drain(job),(0,"n\n"))
        finally:
            job.stop()


class FakeSession:
    terminal = False
    tty = None
    stopping = False

    def __init__(self,args,interactive=False):
        self.args = list(args)
        self.interactive = interactive
        self.events = queue.SimpleQueue()

    def finish(self, payload, code=0):
        self.events.put(("out",json.dumps(payload) + "\n"))
        self.events.put(("done",code))

    def stop(self):
        self.stopping = True
        self.finish({},130)


class InstallationDetailsTests(unittest.TestCase):
    def setUp(self):
        from skydive_pipeline import studio_i18n
        self.addCleanup(studio_i18n.set_language, studio_i18n.language())
        self.language = studio_i18n.set_language
        self.language("en")

    def test_explicit_versions_and_readiness_in_every_language(self):
        data = dict(enabled=True, profile="studio", skyuse_version="9.8.7", freefall_version="1.2.3",
                    version="0.0.0", freefall_revision="a" * 40, tools=["private fixture"])
        for code, ready in (("de", "Einsatzbereit"), ("en", "Ready"), ("es", "Listo"), ("fr", "Prêt"),
                            ("it", "Pronto"), ("pt", "Pronto"), ("zh", "已就绪")):
            with self.subTest(language=code):
                self.language(code)
                self.assertEqual(studio.installation_rows(data),
                                 (("SkyUse Studio", "9.8.7", ready, True), ("Freefall", "1.2.3", ready, True)))

    def test_legacy_version_belongs_to_freefall_and_is_not_an_activation_signal(self):
        from skydive_pipeline import __version__
        rows = studio.installation_rows(dict(enabled=False, version="1.2.3"))
        self.assertEqual(rows[0], ("SkyUse Studio", __version__, "Ready", True))
        self.assertEqual(rows[1], ("Freefall", "1.2.3", "Not enabled", False))
        core = studio.installation_rows(dict(enabled=False, profile="core"))
        self.assertEqual(core[0], ("SkyUse Core", __version__, "Ready", True))
        self.assertEqual(core[1], ("Freefall", "", "Not included in SkyUse Core", False))

    def test_malformed_data_never_supplies_a_status_or_an_arbitrary_label(self):
        for payload in (None, {}, {"enabled": 1}, {"enabled": True, "profile": "core"},
                        {"enabled": False, "profile": "other"}):
            self.assertEqual(studio.installation_rows(payload), ())
        rows = studio.installation_rows(dict(enabled=True, skyuse_version="1.2.3\nprivate fixture",
                                             freefall_version="private fixture", version="1.2.3"))
        self.assertNotIn("private fixture", str(rows))
        self.assertEqual(rows[1][1], "")

    @unittest.skipIf(studio.tk is None, "Tk bindings unavailable")
    def test_only_a_successful_status_gets_an_overview_and_voice_stays_out_of_the_log(self):
        app = studio.Studio.__new__(studio.Studio)
        app.root, app.platform, app.page = Mock(), "win32", "task"
        app.job, app.closing = None, False
        app.preview_planner = app.saved_planner = None
        app.planner_invalid = app.planner_missing = False
        app.note, app.render, app.set_busy, app.activate = Mock(), Mock(), Mock(), Mock()
        app.listener, app.live = Mock(), Mock()
        app.runner = FakeSession
        app.refresh()
        app.job.finish(dict(enabled=True, version="1.2.3"))
        app.poll()
        self.assertTrue(app.installation_checked)
        app.run(["windows"], "fixture", Mock())
        app.job.finish(dict(enabled=True, version="1.2.3", text="Bearer privatefixture"))
        app.poll()
        self.assertFalse(app.installation_checked)
        self.assertIn("1.2.3", app.log)
        self.assertNotIn("privatefixture", app.log)
        app.refresh()
        app.job.finish(dict(enabled=True, version="1.2.3", error="failed"), code=1)
        app.poll()
        self.assertFalse(app.installation_checked)
        for command in ("live", "listen", "dictate"):
            app.run([command], "fixture", Mock())
            app.job.events.put(("out", "private fixture"))
            app.job.events.put(("err", "another private fixture"))
            app.poll()
            self.assertEqual(app.log, "")
            self.assertFalse(app.installation_checked)
            app.job = None


@unittest.skipUnless(sys.platform=="linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY")=="1",
                     "GUI tests require an isolated Xvfb display")
class StudioTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("skydive_pipeline.studio_local_preference.path",
                                return_value=Path(home) / "studio-planner.json"))
        self.root = studio.tk.Tk()
        self.addCleanup(self.root.destroy)
        self.calls, self.errors = [], []
        self.enterContext(patch("skydive_pipeline.studio_discovery.discover", return_value=None))
        self.root.report_callback_exception = lambda *exc:self.errors.append(exc)
        self.browse = self.enterContext(patch.object(studio.learning,"browse",
            return_value={**INDEX,"matches":[ITEM],"offset":0,"more":False}))
        self.find = self.enterContext(patch.object(studio.learning,"find",
            return_value={**INDEX,"matches":[ITEM],"unique":True}))

        def runner(args,interactive=False):
            self.calls.append(list(args))
            return FakeSession(args,interactive)
        self.app = studio.Studio(self.root,platform="win32",runner=runner)
        self.finish({"enabled":True,"tools":[],"version":"test"})

    def finish(self, data, code=0):
        self.app.job.finish(data,code)
        self.wait_done()

    def wait_done(self):
        end = time.monotonic()+2
        while (self.app.job or self.app.search_after is not None) and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.root.update()
        self.assertFalse(self.errors,self.errors)
        self.assertIsNone(self.app.job)
        self.assertIsNone(self.app.search_after)

    def test_details_show_named_versions_and_toggle_the_existing_redacted_output(self):
        app = self.app
        app.refresh()
        self.finish(dict(enabled=True, profile="studio", skyuse_version="9.8.7", freefall_version="1.2.3",
                         freefall_revision="a"*40, tools=["fixture tool"]))
        app.details.invoke()
        self.root.update()
        top, = [w for w in self.root.winfo_children() if isinstance(w, studio.tk.Toplevel)]
        box, = [w for w in top.winfo_children() if isinstance(w, studio.tk.Text)]
        views = [button for row in top.winfo_children() for button in row.winfo_children()
                 if isinstance(button, studio.Button) and button.kind == "segment"]
        self.assertEqual(len(views), 2)
        shown = box.get("1.0", "end-1c")
        for value in ("SkyUse Studio", "9.8.7", "Freefall", "1.2.3"):
            self.assertIn(value, shown)
        self.assertNotIn("fixture tool", shown)
        self.assertNotIn("freefall_revision", shown)
        views[1].invoke()
        self.assertEqual(box.get("1.0","end-1c"), app.log)
        self.assertEqual(str(box["state"]), "disabled")
        views[0].invoke()
        self.assertEqual(box.get("1.0","end-1c"), shown)
        top.destroy()

    def select_item(self, item=ITEM):
        app = self.app
        app.go("learn")
        self.wait_done()
        self.find.return_value = {**INDEX,"matches":[item],"unique":True}
        app.query.set("Editor")
        app.find()
        self.wait_done()
        self.assertFalse(app.window_btn.enabled)
        app.tree.selection_set("0")
        self.root.update()
        self.assertTrue(app.window_btn.enabled)

    def test_selected_app_requires_crop_and_carries_only_the_draft(self):
        app = self.app
        app.editor.insert("1.0","scroll down")
        app.select("source",spec.MIC)
        app.select("mode",spec.LIVE)
        app.activate.set(True)
        app.hosted.set(True)
        app.success_label.set("Old label")
        self.select_item()
        app.window_btn.invoke()
        self.assertEqual(self.calls[-1],["windows","--app-id",ITEM["id"]])
        original = studio.Picker
        dialogs = []
        with patch.object(studio,"Picker",side_effect=lambda *a,**kw:dialogs.append(original(*a,**kw))):
            self.finish({"matched_by":"local_app_index","windows":[WINDOW]})
        self.assertEqual(app.page,"learn")
        picker, = dialogs
        self.assertFalse(picker.use_button.enabled)
        self.assertFalse(picker.tree.selection())
        picker.tree.selection_set("0")
        self.root.update()
        picker.use_button.invoke()
        self.root.update()
        self.assertFalse(self.errors,self.errors)
        self.assertEqual((app.page,app.engine,app.mode,app.source),("task",spec.PILOT,spec.DRY,spec.TEXT))
        self.assertEqual(app.editor.get("1.0","end-1c"),"scroll down")
        self.assertFalse(app.hosted.get() or app.activate.get() or app.success_label.get())
        self.assertEqual(app.target,WINDOW)
        self.assertEqual([cmd[0] for cmd in self.calls],["companion","windows"])

    def test_regular_picker_offered_only_after_explicit_fallback(self):
        app = self.app
        self.select_item(dict(ITEM,launchable=False))
        self.assertFalse(app.open_btn.enabled)
        app.ask = Mock(return_value=False)
        app.window_btn.invoke()
        self.finish({"reason":"no_binding","windows":[]})
        app.ask.assert_called_once()
        self.assertEqual(self.calls[-1],["windows","--app-id",ITEM["id"]])
        app.ask.return_value = True
        app.window_btn.invoke()
        first = app.job
        first.finish({"reason":"ambiguous","windows":[]})
        deadline = time.monotonic()+2
        while app.job is first and time.monotonic()<deadline:
            self.root.update()
            time.sleep(.01)
        self.assertEqual(self.calls[-1],["windows"])
        with patch.object(studio,"Picker") as picker:
            self.finish({"windows":[WINDOW]})
            picker.assert_called_once()
            self.assertIsNone(picker.call_args.args[3])
            self.assertEqual(picker.call_args.kwargs["app_name"],"")
        self.assertEqual(app.page,"learn")
        self.assertFalse(app.target)

    def test_changed_search_invalidates_window_response(self):
        app = self.app
        self.select_item()
        app.window_btn.invoke()
        app.query.set("New query")
        self.assertFalse(app.window_btn.enabled)
        with patch.object(studio,"Picker") as picker:
            self.finish({"matched_by":"local_app_index","windows":[WINDOW]})
            picker.assert_not_called()
        self.assertFalse(app.target)
        self.assertEqual(app.page,"learn")

    def test_short_request_finds_app_then_offers_its_windows_once(self):
        app = self.app
        app.editor.insert("1.0","Öffne „Mein Editor“.")
        app.hosted.set(True)
        app.select("mode",spec.LIVE)
        app.start()
        self.wait_done()
        self.assertEqual((app.page,app.query.get(),app.mode),("learn","Mein Editor",spec.DRY))
        self.assertFalse(app.hosted.get())
        self.find.assert_called_once_with("Mein Editor",limit=studio.PAGE_SIZE)
        self.assertEqual(self.calls,[["companion","status"]])
        self.assertFalse(app.current_app())
        app.tree.selection_set("0")
        self.root.update()
        app.pick_after_open.set(True)
        app.ask = Mock(return_value=True)
        app.open_btn.invoke()
        self.assertEqual(self.calls[-1],["learn","open",ITEM["id"],"--apply","--wait-window-ms","2000"])
        with patch.object(studio,"Picker") as picker:
            self.finish({"id":ITEM["id"],"launched":True,"window_state":"visible",
                         "matched_by":"local_app_index","windows":[WINDOW]})
            picker.assert_called_once()
            self.assertEqual(picker.call_args.args[2],[WINDOW])
        self.assertEqual(len(self.calls),2)
        self.assertFalse(app.target)

    def test_launch_timeout_does_not_repeat_or_retarget(self):
        app = self.app
        self.select_item()
        app.pick_after_open.set(True)
        app.ask = Mock(return_value=True)
        app.open_btn.invoke()
        with patch.object(studio,"Picker") as picker:
            self.finish({"launched":True,"id":ITEM["id"],"window_state":"not_visible","windows":[]})
            self.assertIn("Fenster wählen",app.status["text"])
            picker.assert_not_called()
        self.assertEqual(len(self.calls),2)
        self.assertFalse(app.target)

    def test_search_during_open_cannot_choose_a_different_window(self):
        app = self.app
        self.select_item()
        app.pick_after_open.set(True)
        app.ask = Mock(return_value=True)
        app.open_btn.invoke()
        app.query.set("A different program")
        with patch.object(studio,"Picker") as picker:
            self.finish({"id":ITEM["id"],"launched":True,"window_state":"visible",
                         "matched_by":"local_app_index","windows":[WINDOW]})
            picker.assert_not_called()
        self.assertEqual(len(self.calls),2)
        self.assertFalse(app.target)

    def test_open_app_has_no_side_effects_and_stop_resets_live(self):
        app = self.app
        self.assertEqual(self.calls,[["companion","status"]])
        self.assertEqual(app.mode,spec.DRY)
        app.example()
        app.bind_window({"window":"13.284","app":"Example"},CROP.size,CROP.region)
        app.select("mode",spec.LIVE)
        app.ask = lambda *_:False
        app.start()
        self.assertEqual(len(self.calls),1)
        app.ask = lambda *_:True
        app.start()
        self.assertIn("--live",self.calls[-1])
        self.assertEqual(self.calls[-1][0],"pilot")
        app.start()
        self.assertEqual(len(self.calls),2)
        app.stop()
        self.wait_done()
        self.assertEqual(app.mode,spec.DRY)
        self.assertTrue(app.action.enabled)

    def test_unverified_exit_is_not_reported_as_success(self):
        app = self.app
        app.example()
        app.bind_window({"window":"13.284","app":"Example"},CROP.size,CROP.region)
        app.success_label.set("Page two")
        app.select("mode",spec.LIVE)
        app.ask = lambda *_:True
        app.start()
        self.assertIn("Page two",self.calls[-1])
        self.finish({"outcome":"unverified","verified":False,"reason":"goal_not_observed"},1)
        self.assertIn("nicht erkannt",app.status["text"])
        self.assertEqual(app.mode,spec.DRY)
        app.bind_window({"window":"51.600","app":"Example"},CROP.size,CROP.region)
        self.assertEqual(app.success_label.get(),"")

    def test_learning_find_remember_open_and_clear_require_user(self):
        app = self.app
        app.go("learn")
        self.wait_done()
        self.browse.assert_called_once_with(offset=0,limit=10)
        app.ask = lambda *_:False
        app.scan()
        app.clear()
        self.assertEqual(len(self.calls),1)
        app.query.set("Editor")
        app.find()
        self.wait_done()
        self.find.assert_called_once_with("Editor",limit=10)
        self.assertEqual(len(self.calls),1)
        app.tree.selection_set("0")
        self.root.update()
        app.open_selected()
        self.assertEqual(len(self.calls),1)
        with patch.object(studio,"Nicknames") as manager:
            app.remember()
            manager.assert_called_once_with(self.root, app.t, ITEM, app.refresh_catalog)
        app.ask = lambda *_:True
        app.open_selected()
        self.assertEqual(self.calls[-1],["learn","open",ITEM["id"],"--apply"])
        self.finish({"launched":False})
        self.assertIn("nicht",app.status["text"])
        app.query.set("Other")
        self.assertFalse(app.open_btn.enabled)
        app.clear()
        self.assertEqual(self.calls[-1],["learn","clear","--confirm"])
        self.finish({"enabled":False,"cleared":True})

    def test_picker_voice_and_transitions(self):
        app = self.app
        app.pick_window()
        self.assertEqual(self.calls[-1],["windows"])
        self.finish({"windows":[]})
        picker = studio.Picker(self.root,app.t,[{"window":"13.284","app":"Example","bounds":[0,0,640,480]}],
                               "13.284",CROP.region,app.bind_window)
        self.root.update()
        self.assertTrue(picker.use_button.enabled)
        picker.set_region((0,0,640,480))
        self.assertFalse(picker.use_button.enabled)
        picker.reset()
        picker.use()
        app.select("mode",spec.LIVE)
        app.select("source",spec.MIC)
        self.assertEqual((app.mode,app.engine),(spec.DRY,spec.PILOT))
        self.assertEqual(app.action.text,"Als Entwurf")
        # Full-screen voice remains available only on an explicit engine change.
        app.select("engine",spec.FREEFALL)
        app.select("source",spec.MIC)
        self.assertEqual((app.mode,app.engine),(spec.DRY,spec.FREEFALL))
        app.provider.set("vllm:example")
        app.ask = lambda *_:False
        app.start()
        self.assertIn("lokale Sprache",app.status["text"])
        app.companion["local_stt"] = True
        app.start()
        self.assertEqual(self.calls,[["companion","status"],["windows"]])
        app.ask = lambda *_:True
        app.start()
        self.assertIn("--voice",self.calls[-1])
        self.finish({})
        app.select("engine",spec.NATIVE)
        app.go("settings")
        self.finish({"enabled":False})
        app.go("task")
        self.assertEqual(app.action.text,"Einrichten")

    def test_dictation_preserves_scope_and_cannot_start_a_task(self):
        app = self.app
        app.bind_window(WINDOW,CROP.size,CROP.region)
        app.editor.insert("1.0","Original")
        app.select("mode",spec.LIVE)
        app.activate.set(True)
        app.hosted.set(True)
        app.select("source",spec.MIC)
        app.companion["local_stt"] = True
        app.ask = lambda *_:False
        app.start()
        self.assertEqual(len(self.calls),1)
        app.ask = lambda *_:True
        app.start()
        self.assertEqual(self.calls[-1],["dictate","--voice","--stt","parakeet:v3"])
        self.finish({"text":"Spoken text","applied":0})
        self.assertEqual(len(self.calls),2)
        self.assertEqual((app.engine,app.mode,app.source),(spec.PILOT,spec.DRY,spec.TEXT))
        self.assertEqual((app.region,app.target),(CROP.region,WINDOW))
        self.assertFalse(app.hosted.get() or app.activate.get())
        self.assertEqual(app.editor.get("1.0","end-1c"),"Original\nSpoken text")
        self.assertNotIn("Spoken text",app.log)

    def test_dictation_rejects_hosted_stt_and_drops_cancelled_output(self):
        app = self.app
        app.select("engine",spec.NATIVE)
        app.select("source",spec.MIC)
        app.companion["local_stt"] = True
        app.ask = lambda *_:True
        app.stt.set("openai:example")
        app.start()
        self.assertEqual(len(self.calls),1)
        app.stt.set("parakeet:v3")
        app.start()
        app.job.stopping = True
        self.finish({"text":"Discarded","applied":0})
        self.assertEqual(app.engine,spec.NATIVE)
        self.assertNotIn("Discarded",app.draft+app.log)
        self.assertEqual(len(self.calls),2)

    def test_settings_checks_decision_service_without_choosing_for_the_user(self):
        app = self.app
        app.go("settings")
        self.assertEqual(self.calls[-1],["companion","status","--decision"])
        self.finish({"enabled":True,"decision":{"state":"missing"}})
        self.assertFalse(app.model_button.enabled)
        self.assertIn("Modellmanager", app.decision_label["text"])
        app.model_button.invoke()
        self.assertEqual(app.decider.get(),"local")
        app.decision_refresh.invoke()
        self.assertFalse(app.decision_refresh.enabled)
        result = {"state":"ready","capabilities":["choice","text","image","motion_facts"]}
        self.finish({"enabled":True,"decision":result})
        self.assertIn("Text und Bild",studio.decision_note(result))
        self.assertIn("Bewegungsdaten", app.decision_label["text"])
        self.assertEqual(app.decider.get(),"local")
        app.model_button.invoke()
        self.assertEqual(app.decider.get(),"skyuse")
        app.refresh()
        self.assertFalse(app.model_button.enabled)
        self.assertNotIn("Bereitschaft", app.decision_label["text"])
        self.finish({"enabled":True,"decision":{"state":"expired"}})
        self.assertIn("abgelaufen", app.decision_label["text"])
        self.assertFalse(app.model_button.enabled)
        self.assertEqual(app.decider.get(),"skyuse")
        app.rules_button.invoke()
        self.assertEqual(app.decider.get(),"local")

    def test_failed_decision_refresh_cannot_reenable_the_previous_selection(self):
        app = self.app
        app.go("settings")
        self.finish({"enabled":True,"decision":{"state":"ready"}})
        app.model_button.invoke()
        app.decision_refresh.invoke()
        self.finish({"error":"connection_failed"}, 1)
        self.assertFalse(app.model_button.enabled)
        self.assertTrue(app.decision_refresh.enabled)
        self.assertIn("unbekannt", app.decision_label["text"])
        self.assertEqual("skyuse", app.decider.get())
        app.decision_refresh.invoke()
        self.finish({"enabled":True,"decision":{"state":"configured"}})
        self.assertTrue(app.model_button.enabled)
        self.assertIn("ungeprüft", app.decision_label["text"])

    def test_live_binding_loss_links_to_connection_without_replaying(self):
        app = self.app
        app.decider.set("skyuse")
        for reason, uncertain, clue in (("local_decision_required",False,"nicht verfügbar"),
                                        ("local_decision_changed",False,"geändert"),
                                        ("local_decision_changed",True,"letzte Aktion")):
            app.go("live")
            app.live.apply.set(True)
            app.run(["live"],"Live",app.live.finished)
            self.finish({"reason":reason, "check_effect_before_retry":uncertain}, 1)
            self.assertIn(clue, app.status["text"])
            self.assertFalse(app.live.apply.get())
            self.assertTrue(app.reconnect.winfo_ismapped())
            count = len(self.calls)
            app.reconnect.invoke()
            self.assertEqual(app.page,"settings")
            self.finish({"enabled":True,"decision":{"state":"off"}})
            self.assertEqual(self.calls[count:], [["companion","status","--decision"]])
            self.assertFalse(app.reconnect.winfo_ismapped())
            self.assertEqual(app.decider.get(),"skyuse")

    def test_terminal_approval_only_on_explicit_word(self):
        app = self.app
        with patch.object(studio.simpledialog,"askstring",side_effect=[None,"live","ja","ja"]), \
             patch.object(app,"job") as job:
            app.prompt("Type 'live' to continue:")
            job.answer.assert_called_with("n")
            app.prompt("Type 'live' to continue:")
            job.answer.assert_called_with("live")
            app.prompt("Run it? [y/N]")
            job.answer.assert_called_with("y")
            app.prompt("Press Enter to accept, or type n and Enter to stop:")
            job.answer.assert_called_with("")


if __name__ == "__main__":
    unittest.main()
