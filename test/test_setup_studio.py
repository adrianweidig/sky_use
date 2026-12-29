"""GUI tests are opt-in under an isolated Xvfb. No test invokes a real installer or app."""
import ast
import io
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import setup_studio as setup


def layout(base, windows=False):
    home = base/"SkyUse"
    python = home/"pipeline-venv"/("Scripts/python.exe" if windows else "bin/python")
    return SimpleNamespace(ROOT=home,BASE=base,PYTHON=python,WIN=windows,MARKER=home/"install.json",
                           VERSION="4.0.0",client_path=Mock(return_value="client"))


def create_fixture(config):
    for name in (config.MARKER,config.PYTHON,config.ROOT/"scripts/skyuse_studio.py"):
        name.parent.mkdir(parents=True,exist_ok=True)
        name.touch()
    if config.WIN:
        config.PYTHON.with_name("pythonw.exe").touch()


def drain(events):
    result = []
    while not events.empty():
        result.append(events.get())
    return result


class SetupLanguageTests(unittest.TestCase):
    def test_installer_catalogs_cover_the_same_controls_and_diagnostics(self):
        from skydive_pipeline.setup_translations import TRANSLATIONS
        expected = {en for en, _ in (*setup.STAGES.values(), *setup.ERRORS.values())}
        tree = ast.parse(Path(setup.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            if name in ("tr", "translate"):
                words = node.args[1:] if name == "translate" else node.args
                if len(words) == 2 and isinstance(words[0], ast.Constant):
                    expected.add(words[0].value)
        self.assertEqual(set(TRANSLATIONS), set(setup.LANGUAGE_CODES[2:]))
        for code, messages in TRANSLATIONS.items():
            with self.subTest(language=code):
                self.assertEqual(set(messages), expected)
                for source, value in messages.items():
                    self.assertTrue(value.strip() and value.isprintable(), source)
                    self.assertEqual(source.startswith(" "), value.startswith(" "), source)
                    for product in ("SkyUse", "Python", "Freefall", "Rust", "Cargo", "Tk", "Studio"):
                        if product in source:
                            self.assertIn(product, value)

    def test_system_language_and_english_fallback_without_studio_preferences(self):
        self.assertEqual(setup.LANGUAGE_CODES[:2], ("en", "de"))
        self.assertCountEqual(setup.LANGUAGE_CODES, setup.LANGUAGES)
        en, de = setup.STAGES["check"]
        catalogues = {code: {en: code} for code in setup.LANGUAGE_CODES[2:]}
        module = SimpleNamespace(TRANSLATIONS=catalogues)
        with patch.dict(sys.modules, {"skydive_pipeline.setup_translations": module}), \
                patch("skydive_pipeline.studio_i18n._file", side_effect=AssertionError):
            for index, code in enumerate(setup.LANGUAGE_CODES):
                with self.subTest(code=code), patch.object(setup, "system_language", return_value=code):
                    self.assertEqual(setup.language(), index)
                    self.assertEqual(setup.translate(index, en, de), {"en": en, "de": de}.get(code, code))
                    if index >= 2:
                        self.assertEqual(setup.translate(index, *setup.ERRORS["managed"]), setup.ERRORS["managed"][0])
            with patch.object(setup, "system_language", return_value="unknown"):
                self.assertEqual(setup.language(), 0)

    def test_translated_console_hints_without_tk_or_display(self):
        translations = {"Install Python with Tk.": "Installa Python con Tk.",
                        "A graphical desktop is required.": "Serve un desktop grafico."}
        module = SimpleNamespace(TRANSLATIONS={"it": translations})
        missing_display = SimpleNamespace(Tk=Mock(side_effect=RuntimeError), TclError=RuntimeError)
        with patch.dict(sys.modules, {"skydive_pipeline.setup_translations": module}), \
                patch.object(sys, "platform", "linux"), patch.object(setup, "system_language", return_value="it"):
            for tk, expected in zip((None, missing_display), translations.values()):
                with patch.object(setup, "tk", tk), patch.object(sys, "stderr", io.StringIO()) as output:
                    self.assertEqual(setup.main(), 2)
                    self.assertEqual(output.getvalue().strip(), expected)


class SetupTests(unittest.TestCase):
    @staticmethod
    def install_reviewed(cfg, choices, events):
        setup.install(cfg,choices,events,setup.downloads.plan(choices,setup.managed(cfg)))

    def test_no_download_without_consent_or_after_choice_changed(self):
        choice = dict(plugin=True,studio=False,speech=False)
        plan = setup.downloads.plan(choice)
        self.assertFalse(plan.model or plan.redist)
        self.assertNotIn("ONNX",plan.packages)
        self.assertNotIn("segno",plan.packages)
        setup.install(self.config,choice,self.events)
        choice["speech"]=True
        setup.install(self.config,choice,self.events,plan)
        self.assertEqual(drain(self.events),[("error","setup")]*2)
        self.spawn.assert_not_called()
        self.assertIn("ONNX",setup.downloads.plan(choice).packages)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = layout(Path(tmp.name)/"User (local)")
        self.events = queue.SimpleQueue()
        self.spawn = self.enterContext(patch.object(setup.subprocess,"Popen"))
        self.enterContext(patch.object(setup.subprocess,"CREATE_NO_WINDOW",0x08000000,create=True))

    def test_pip_opt_out_and_official_runtime_redirect(self):
        import urllib.request
        with patch.dict(os.environ, PIP_NO_CACHE_DIR="1", PIP_EXTRA_INDEX_URL="https://invalid.example"):
            env=setup.downloads.environment()
            self.assertEqual(env["PIP_NO_CACHE_DIR"],"1")
            self.assertNotIn("PIP_EXTRA_INDEX_URL",env)
        follow=setup.downloads._MicrosoftOnly().redirect_request
        for arch in ("arm64","x64"):
            req=urllib.request.Request(f"https://aka.ms/vc14/vc_redist.{arch}.exe")
            official=f"https://aka.ms/vs/18/release/vc_redist.{arch}.exe"
            self.assertEqual(follow(req,None,301,"",{},official).full_url,official)
            for url in (official.replace("https:", "http:"),"https://aka.ms/other",
                        "https://download.visualstudio.microsoft.com.example.com/x.exe"):
                with self.assertRaises(OSError):
                    follow(req,None,301,"",{},url)

    def test_model_download_is_skipped_when_available_and_checked_after_transfer(self):
        import skyuse_companion as companion
        cfg={"venv":"1"*16}
        ready=SimpleNamespace(stdout="parakeet:v3 ready\n")
        missing=SimpleNamespace(stdout="parakeet:v3 missing\n")
        worker=self.spawn.return_value.__enter__.return_value
        worker.stdout=io.StringIO("progress 0.43\nready\n")
        worker.wait.return_value=0
        with patch.object(subprocess,"run",side_effect=[ready,missing,ready]) as status:
            args=(self.config.ROOT,cfg,"parakeet:v3",self.events)
            setup.downloads.ensure_speech(*args)
            self.spawn.assert_not_called()
            setup.downloads.ensure_speech(*args)
            self.assertEqual(status.call_count,3)
        self.spawn.assert_called_once()
        cmd=self.spawn.call_args.args[0]
        self.assertEqual(cmd[0],companion.python_path(self.config.ROOT,cfg))
        self.assertEqual(cmd[-3:],["speech-model","install","parakeet:v3"])
        self.assertEqual(drain(self.events),[("stage","model"),("percent",43)])

    def test_isolated_interpreter_and_explicit_client_flags(self):
        cfg = layout(self.config.BASE,True)
        values = {k:True for k in ("freefall","shortcut","speech","codex","hermes","claude","--other")}
        with patch.object(sys,"executable",str(cfg.BASE/"pythonw.exe")):
            cmd = setup.command(cfg,values,(3,13),True)
        self.assertEqual(cmd,[str(cfg.BASE/"python.exe"),"-I","-B","-X","utf8",
                             str(setup.SOURCE/"bootstrap.py"),"install","--with-freefall","--local-stt",
                             "--shortcut","--client","codex","--client","claude","--client","hermes"])
        self.assertNotIn("--local-stt",setup.command(cfg,values,(3,14),True))
        self.assertNotIn("--local-stt",setup.command(cfg,values,(3,11),True))
        self.assertNotIn("--local-stt",setup.command(cfg,{"speech":True},(3,12),True))
        self.assertIn("--local-stt",setup.command(cfg,values,(3,12),True))
        for flag in ("--with-freefall","--local-stt"):
            self.assertNotIn(flag,setup.command(cfg,values,(3,13),False))

    def test_windows_launcher_registration_is_opt_in_and_requires_shortcut(self):
        windows = layout(self.config.BASE, True)
        opts = {"shortcut":True, "register_launcher":True}
        self.assertEqual(setup.command(windows, opts)[-2:], ["--shortcut", "--register-launcher"])
        self.assertNotIn("--register-launcher", setup.command(self.config, opts))
        opts["shortcut"] = False
        self.assertNotIn("--register-launcher", setup.command(windows, opts))

    def test_independent_components_and_client_opt_in(self):
        from itertools import product
        cfg = layout(self.config.BASE, True)
        for plugin, studio, voice in product((False,True),repeat=3):
            selected = dict(plugin=plugin,studio=studio,speech=voice,shortcut=True,
                            codex=True,**{"cline-cli":True},register_launcher=True)
            if not any((plugin,studio,voice)):
                with self.assertRaises(ValueError):
                    setup.command(cfg,selected,(3,13),True)
                continue
            cmd = setup.command(cfg,selected,(3,13),True)
            profile = ("voice" if studio else "voice-only") if voice else ("studio" if studio else "core")
            self.assertEqual(cmd[cmd.index("--profile")+1],profile)
            self.assertEqual("--shortcut" in cmd,voice or studio)
            self.assertEqual("--register-launcher" in cmd,studio)
            self.assertEqual([cmd[i+1] for i,x in enumerate(cmd) if x=="--client"],
                             ["codex","cline-cli"] if plugin else [])
        with self.assertRaises(ValueError):
            setup.command(cfg,dict(studio=False,speech=True),(3,14),True)

    def test_managed_installation_prevents_even_preflight(self):
        cfg = layout(self.config.BASE,True)
        marker = cfg.BASE/"SkydiveLocal"/"install.json"
        marker.parent.mkdir(parents=True)
        marker.write_text("managed","utf-8")
        self.install_reviewed(cfg,{"codex":True},self.events)
        self.assertEqual(drain(self.events),[("error","managed")])
        self.assertEqual(marker.read_text("utf-8"),"managed")
        self.assertFalse(cfg.ROOT.exists())
        self.spawn.assert_not_called()
        cfg.client_path.assert_not_called()
        with patch.object(Path,"lstat",side_effect=PermissionError()):
            self.assertTrue(setup.managed(cfg))

    def test_official_parser_accepts_only_the_selected_install_actions(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("fixture_bootstrap",setup.SOURCE/"bootstrap.py")
        boot = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ,{k:str(self.config.BASE) for k in ("LOCALAPPDATA","XDG_DATA_HOME","HOME")}):
            spec.loader.exec_module(boot)
        selected = dict(freefall=True,shortcut=True,speech=True,codex=True,hermes=True)
        argv = setup.command(boot,selected,(3,13),True)
        with (patch.object(sys,"argv",argv[5:]),patch.object(boot,"install") as core,
              patch.object(boot.companion,"recorded",return_value={}),
              patch.object(boot.companion,"install") as companion,
              patch.object(boot,"run") as run,patch.object(boot,"connect") as connect):
            boot.main()
        core.assert_called_once_with()
        companion.assert_called_once_with(boot.ROOT,local_stt=True)
        self.assertEqual(run.call_args.args[0][-2:],["shortcut","install"])
        self.assertEqual([call.args for call in connect.call_args_list],[("codex",),("hermes",)])
        self.spawn.assert_not_called()

    def test_client_preflight_only_for_selected_clients(self):
        self.config.client_path.return_value = None
        self.install_reviewed(self.config,{"codex":False,"claude":True},self.events)
        self.config.client_path.assert_called_once_with("claude")
        self.spawn.assert_not_called()
        self.assertEqual(drain(self.events),[("error","client.claude")])

    def fake_bootstrap(self, text, code):
        worker = self.spawn.return_value.__enter__.return_value
        worker.stdout = io.StringIO(text)
        worker.wait.return_value = code

    def test_progress_and_real_install_path_required_for_success(self):
        cfg = layout(self.config.BASE,True)
        self.fake_bootstrap("Collecting package\nSkyUse 4 · 10 Dateien aktualisiert · PRIVATE\n"
                            "SkyUse + Freefall 1 · 9 tools\n{\"installed\": true}\n",0)
        create_fixture(cfg)
        self.install_reviewed(cfg,{"freefall":True,"shortcut":True,"hermes":True},self.events)
        self.assertEqual(drain(self.events),[("stage","packages"),("stage","freefall"),
                                             ("stage","shortcut"),("stage","clients"),("done","")])
        args,kw = self.spawn.call_args
        self.assertIsInstance(args[0],list)
        self.assertFalse(kw.get("shell"))
        self.assertEqual(kw["creationflags"],subprocess.CREATE_NO_WINDOW)
        self.assertEqual(kw["stdin"],subprocess.DEVNULL)
        self.assertEqual(kw["cwd"],setup.SOURCE)
        self.assertEqual(self.spawn.call_count,1)
        self.fake_bootstrap("",0)
        self.install_reviewed(self.config,{},self.events)
        self.assertEqual(drain(self.events),[("error","setup")])

    def test_raw_diagnostics_cannot_reach_the_ui(self):
        for diagnostic,code in (("ConnectionError","network"),("permission denied","permissions"),
                                ("Cargo fehlt","rust"),("No space left on device","space"),
                                ("Lokale Änderung geschützt","local"),("unclassified","setup")):
            self.fake_bootstrap(f"token=PRIVATE {diagnostic}\nPRIVATE\n",1)
            self.install_reviewed(self.config,{},self.events)
            self.assertEqual(drain(self.events),[("error",code)])
        self.spawn.side_effect = OSError("PRIVATE")
        self.install_reviewed(self.config,{},self.events)
        self.assertEqual(drain(self.events),[("error","setup")])

    def test_launch_uses_installed_studio_and_detaches(self):
        for windows in (True,False):
            cfg = layout(self.config.BASE/str(windows),windows)
            create_fixture(cfg)
            setup.launch(cfg)
            args,kw = self.spawn.call_args
            interpreter = cfg.PYTHON.with_name("pythonw.exe") if windows else cfg.PYTHON
            self.assertEqual(args[0],[str(interpreter),"-I","-B","-X","utf8",str(cfg.ROOT/"scripts/skyuse_studio.py")])
            self.assertEqual(kw["cwd"],cfg.ROOT)
            self.assertTrue(kw["close_fds"])
            self.assertEqual(kw["start_new_session"],not windows)
            self.assertFalse(kw.get("shell"))
            for key in ("stdin","stdout","stderr"):
                self.assertEqual(kw[key],subprocess.DEVNULL)
            with patch.object(setup,"SOURCE",cfg.BASE):
                with self.assertRaises(OSError):
                    setup.launch(cfg)


@unittest.skipUnless(sys.platform=="linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY")=="1",
                     "Use a dedicated Linux Xvfb display")
class SetupUiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = layout(Path(tmp.name),True)
        self.spawn = self.enterContext(patch.object(setup.subprocess,"Popen"))
        self.root = setup.tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc:self.errors.append(exc)

    def pick_language(self, app, code):
        box = app.language_box
        index = setup.LANGUAGE_CODES.index(code)
        box.current(index)
        box.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertFalse(self.errors)
        self.assertEqual(app.lang, index)
        self.assertIs(app.language_box, box)
        self.assertEqual(box.get(), setup.LANGUAGES[code])

    def test_language_field_keeps_choices_and_keyboard_focus_without_pillow(self):
        from skydive_pipeline.setup_translations import TRANSLATIONS
        with patch.dict(sys.modules, {"PIL": None}), patch.object(sys, "version_info", (3, 13)), \
                patch("skydive_pipeline.studio_i18n._file", side_effect=AssertionError):
            app = setup.Setup(self.root, self.config, 0)
            self.root.update()
            for key in ("register_launcher", "speech", "claude", "hermes"):
                app.choices[key].set(True)
            chosen = {key: var.get() for key, var in app.choices.items()}
            box = app.language_box
            self.assertTrue(box.instate(["readonly"]))
            self.assertTrue(box.tk.getboolean(box["takefocus"]))
            self.assertEqual(tuple(box["values"]), tuple(setup.LANGUAGES[c] for c in setup.LANGUAGE_CODES))
            box.focus_force()
            self.root.update()
            # Use Tk's own popup and list bindings on the isolated Xvfb display.
            box.event_generate("<Down>")
            self.root.update()
            popup = box.tk.call("focus")
            self.assertNotEqual(str(popup), str(box))
            for key in ("<Down>", "<Return>"):
                box.tk.call("event", "generate", popup, key)
            self.root.update()
            self.assertEqual(app.lang, 1)
            self.assertEqual(app.action.text, "Weiter")
            for code in (*setup.LANGUAGE_CODES[2:], "en"):
                with self.subTest(code=code):
                    self.pick_language(app, code)
                    self.assertEqual(app.action.text, TRANSLATIONS[code]["Next"] if code != "en" else "Next")
                    self.assertEqual({k: var.get() for k, var in app.choices.items()}, chosen)
                    self.assertIs(self.root.focus_get(), box)
                    self.assertLessEqual(app.account.winfo_reqwidth(), app.account.winfo_width())
        self.assertEqual(self.config.client_path.call_count, len(setup.CLIENTS))
        self.spawn.assert_not_called()

    def test_defaults_localization_and_speech_dependency(self):
        with patch.object(setup,"system_language",side_effect=["de","en"]):
            self.assertEqual(setup.language(),1)
            self.assertEqual(setup.language(),0)
        with patch.object(sys,"version_info",(3,13)):
            app=setup.Setup(self.root,self.config,1)
        self.root.update()
        self.assertTrue(app.choices["studio"].get())
        self.assertFalse(app.choices["plugin"].get() or app.choices["speech"].get())
        self.assertEqual(app.detected,tuple(setup.CLIENTS))
        app.toggle.invoke()
        self.root.update()
        app.choices["register_launcher"].set(True)
        app.choices["shortcut"].set(False)
        self.assertFalse(app.choices["register_launcher"].get())
        app.choices["studio"].set(False)
        self.assertFalse(app.action.enabled)
        app.choices["speech"].set(True)
        self.assertTrue(app.action.enabled)
        self.assertEqual(setup.components(app.selection()),"voice-only")
        app.render(0)
        self.root.update()
        self.assertEqual(app.action.text,"Next")
        self.assertFalse(self.errors)
        self.spawn.assert_not_called()

    def test_32_bit_disables_freefall(self):
        with patch.object(sys,"maxsize",2**31-1):
            app=setup.Setup(self.root,self.config,0)
        self.assertFalse(app.choices["freefall"].get())
        self.assertFalse(app.speech_button.enabled)
        self.spawn.assert_not_called()

    def test_no_second_install_or_launch_on_managed_machine(self):
        marker = self.config.BASE/"SkydiveLocal/install.json"
        marker.parent.mkdir()
        marker.touch()
        app = setup.Setup(self.root,self.config,1)
        self.root.update()
        self.pick_language(app, "it")
        self.assertEqual(app.state,"managed")
        card = app.base.winfo_children()[0]
        self.assertEqual(card.body.winfo_children()[-1]["text"], app.tr(*setup.ERRORS["managed"]))
        app.begin()
        app.open()
        self.spawn.assert_not_called()

    def test_one_worker_and_explicit_open_only(self):
        started,release = threading.Event(),threading.Event()
        def fake_install(config,selected,events,consent):
            started.set()
            events.put(("stage","freefall"))
            release.wait(2)
            events.put(("done",""))
        app = setup.Setup(self.root,self.config,1)
        self.root.update()
        with patch.object(setup,"install",side_effect=fake_install) as install:
            app.begin()
            self.assertEqual(app.state,"review")
            app.back()
            self.assertEqual(app.state,"choose")
            install.assert_not_called()
            app.begin()
            self.pick_language(app,"de")
            self.assertIn("Downloads erlauben",app.action.text)
            app.confirm()
            app.confirm()
            self.assertTrue(started.wait(1))
            self.assertEqual(app.state,"busy")
            self.pick_language(app, "fr")
            self.assertTrue(app.progress["text"].startswith(app.tr(*setup.STAGES[app.stage])))
            release.set()
            end = time.monotonic()+2
            while app.state=="busy" and time.monotonic()<end:
                self.root.update()
                time.sleep(.01)
            self.assertEqual(app.state,"done")
            self.pick_language(app, "zh")
            install.assert_called_once()
        self.assertFalse(self.errors)
        self.spawn.assert_not_called()
        with patch.object(setup,"launch") as launch,patch.object(self.root,"destroy") as close:
            app.open()
            launch.assert_called_once_with(self.config,voice=False,managed_install=False)
            close.assert_called_once()


if __name__=="__main__":
    unittest.main()
