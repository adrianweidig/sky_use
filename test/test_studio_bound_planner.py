"""One checked planner per explicit Studio job. Tests use neutral in-memory and loopback fixtures."""
from contextlib import redirect_stderr
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / "scripts"))
from skydive_pipeline import studio_commands as spec, studio_i18n as i18n, studio_process
from skydive_pipeline import studio_local_preference as preference, protected_planner as protected
from skydive_pipeline.studio_bound_planner import MARKER, OPTION, job_environment, request_target, with_target
from skydive_pipeline.studio_local_endpoint import Target, SERVERS, default_url

DISPLAY = sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1"
EXAMPLE = Target("vllm","http://127.0.0.1:8809/lab/v1","fixture/vision-v1")
WINDOW = {"window":"123.456","app":"Example.exe","bounds":[10,10,960,600]}
REGION = (120,100,520,400)


def command(action, target=EXAMPLE):
    parts = (action, "--window", WINDOW["window"], "--region", *map(str,REGION),
             "--provider", target.provider, "--decider", "local", "--text", "Describe the region")
    if action=="live":
        parts += ("--share-window","--stdio")
    return with_target(spec.Plan(parts,"Fixture"),target).args


def environment(args,target=EXAMPLE):
    return job_environment(args,target)


class IsolatedVoiceTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows DLL lookup")
    def test_isolated_live_can_find_audio_libraries_without_inheriting_user_path(self):
        import subprocess
        with patch.dict(os.environ, PATH=r"C:\untrusted-bin", HF_TOKEN="fixture",
                        PROGRAMDATA=r"C:\ProgramData"):
            env = environment(command("live"))
        self.assertNotIn("HF_TOKEN", env)
        self.assertNotIn("untrusted-bin", env["PATH"])
        self.assertEqual(len(env["PATH"].split(os.pathsep)), 1)
        self.assertTrue(Path(env["PATH"]).is_absolute())
        self.assertTrue((Path(env["PATH"]) / "kernel32.dll").is_file())
        from skydive_pipeline import app_inventory
        with patch.dict(os.environ, env, clear=True):
            self.assertIn(Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
                          list(app_inventory._menus()))
        code = "import ctypes.util; ctypes.util.find_library('portaudio')"
        if importlib.util.find_spec("sounddevice"):
            code += "; import sounddevice"
        subprocess.run([sys.executable, "-I", "-B", "-c", code], env=env,
                       stdin=subprocess.DEVNULL, check=True, timeout=15)


class PlannerPreferenceTests(unittest.TestCase):
    """No real profiles, child processes, network, model or display."""

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.file = root / "studio-planner.json"
        self.enterContext(patch.object(preference, "path", return_value=self.file))
        self.enterContext(patch.object(protected, "credentials", side_effect=AssertionError))
        self.current = self.enterContext(patch.object(protected, "current", return_value="ab" * 16))

    def test_roundtrip_contains_only_the_checked_loopback_target(self):
        self.assertIsNone(preference.load())
        preference.save(EXAMPLE)
        self.assertEqual(preference.load(), EXAMPLE)
        self.assertEqual(json.loads(self.file.read_bytes()),
                         dict(server=EXAMPLE.server, url=EXAMPLE.url, model=EXAMPLE.model))
        self.current.assert_not_called()
        with patch.object(preference.os, "replace", side_effect=OSError("private detail")):
            with self.assertRaisesRegex(ValueError, "^invalid_studio_planner$"):
                preference.save(Target("vllm", EXAMPLE.url, "other"))
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])
        self.assertEqual(preference.load(), EXAMPLE)
        preference.save(None)
        preference.save(None)
        self.assertFalse(self.file.exists())

    def test_rejects_noncanonical_urls_private_fields_and_unusable_models(self):
        good = dict(server=EXAMPLE.server, url=EXAMPLE.url, model=EXAMPLE.model)
        for change in (dict(url="http://remote.invalid/v1"), dict(url="http://user:pass@127.0.0.1/v1"),
                       dict(url="http://127.0.0.1/v1?token=x"), dict(url="http://localhost/v1"),
                       dict(model="x:cloud"), dict(model="hf_private"), dict(model=""), dict(model=[]),
                       dict(server="hosted"), dict(mic=True), dict(allow_hosted=True), dict(secret="hidden"),
                       dict(protected="ab" * 16)):
            with self.subTest(change=change):
                self.file.write_text(json.dumps({**good, **change}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "^invalid_studio_planner$"):
                    preference.load()
        for body in (b"\xff", b" " * 1025, b'{"protected":"bad"}', b'{"model":"bad",' + json.dumps(good)[1:].encode()):
            self.file.write_bytes(body)
            with self.assertRaises(ValueError):
                preference.load()
        with self.assertRaises(ValueError):
            preference.save(Target("vllm", EXAMPLE.url))

    def test_hardlinked_file_cannot_be_loaded_replaced_or_deleted(self):
        preference.save(EXAMPLE)
        other = self.file.with_name("untouched")
        try:
            os.link(self.file, other)
        except OSError:
            self.skipTest("Hard links unavailable")
        original = other.read_bytes()
        for action in (preference.load, lambda: preference.save(EXAMPLE), lambda: preference.save(None)):
            with self.assertRaises(ValueError):
                action()
        self.assertEqual(other.read_bytes(), original)
        self.assertTrue(self.file.samefile(other))

    def test_protected_preference_stays_bound_to_the_checked_generation(self):
        target = protected.checked(protected.CHAT, "ab" * 16)
        preference.save(target)
        self.assertEqual(json.loads(self.file.read_bytes()), {"protected": target.binding})
        args = command("live", target)
        self.current.return_value = "cd" * 16
        self.current.reset_mock()
        restored = preference.load()
        self.current.assert_not_called()
        self.assertEqual(restored, target)
        with self.assertRaises(ValueError):
            environment(args, restored)
        with self.assertRaises(ValueError):
            preference.save(restored)
        preference.save(None)
        self.assertIsNone(preference.load())


@unittest.skipUnless(importlib.util.find_spec("tkinter"), "Tk bindings unavailable")
class PlannerFlowTests(unittest.TestCase):
    def setUp(self):
        import skyuse_studio
        from skydive_pipeline import studio_choices
        self.ui = studio_choices
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("en")
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.file = tmp / "studio-planner.json"
        self.enterContext(patch.object(preference, "path", return_value=self.file))
        self.enterContext(patch.object(protected, "credentials", side_effect=AssertionError))
        self.current = self.enterContext(patch.object(protected, "current", return_value="ab" * 16))
        # Exercise the actual Studio transitions without creating Tcl/Tk.
        s = self.s = skyuse_studio.Studio.__new__(skyuse_studio.Studio)
        s.voice_only = False
        s.platform, s.companion = "win32", {"enabled": True}
        s.page, s.source, s.engine = "settings", spec.TEXT, spec.PILOT
        s.job, s.closing = None, False
        for name in ("provider", "decider", "live", "activate", "hosted", "listener", "note", "cancel_search",
                     "render", "set_busy", "reconnect", "refresh", "root", "runner", "planner_label"):
            setattr(s, name, Mock())
        s.reconnect.winfo_manager.return_value = ""
        s.listener.profile = None
        s.runner.return_value.stopping = s.runner.return_value.terminal = False
        s.live.result = {"outcome": "stopped", "reason": "user_stop"}
        self.ui.load_planner(s)

    def test_save_stays_on_page_and_binds_successive_jobs_until_explicit_reset(self):
        s = self.s
        self.assertTrue(s.use_planner(EXAMPLE))
        self.assertEqual(s.page, "settings")
        self.assertIsNone(s.preview_planner)
        s.runner.assert_not_called()
        s.hosted.set.assert_called_with(False)
        s.activate.set.assert_called_with(False)
        self.assertEqual(s.mode, spec.DRY)
        self.ui.load_planner(s)  # Studio startup
        for action, page in (("pilot", "task"), ("live", "live")):
            s.go("listen")
            s.go(page)
            s.planner_status()
            label = s.planner_label.configure.call_args.kwargs["text"]
            self.assertIn("Saved", label)
            self.assertIn(EXAMPLE.url, label)
            s.run(command(action), "fixture", Mock())
            self.assertEqual(s.runner.call_args.kwargs["local_planner"], EXAMPLE)
            s.done(0)
            self.assertEqual(s.local_planner, EXAMPLE)
            self.assertEqual(preference.load(), EXAMPLE)
        s.go("settings")
        s.direct()
        self.assertIsNone(s.local_planner)
        self.assertEqual(preference.selection(), (EXAMPLE, "local"))
        self.assertIsNone(preference.load())
        self.ui.load_planner(s)
        self.assertIsNone(s.local_planner)
        self.assertEqual(s.paused_planner, EXAMPLE)
        s.provider.get.return_value = ""
        s.choose_rules("skyuse")
        self.ui.load_planner(s)
        s.decider.set.assert_called_with("skyuse")
        self.assertIsNone(self.ui.task_planner(s))
        self.assertEqual(preference.selection(), (EXAMPLE, "skyuse"))
        s.choose_planner()
        self.assertEqual(self.ui.task_planner(s), EXAMPLE)
        s.decider.set.assert_called_with("local")
        self.assertEqual(preference.selection(), (EXAMPLE, None))

    def test_decision_only_and_freefall_are_deliberate_independent_choices(self):
        s = self.s
        s.provider.get.return_value = ""
        s.choose_rules("skyuse")
        self.assertEqual(json.loads(self.file.read_bytes()), {"direct": "skyuse"})
        self.ui.load_planner(s)
        self.assertIsNone(s.local_planner)
        s.decider.set.assert_called_with("skyuse")
        s.engine = spec.FREEFALL
        self.assertTrue(s.use_planner(EXAMPLE))
        self.assertEqual(s.engine, spec.FREEFALL)
        self.assertEqual(self.ui.task_planner(s), EXAMPLE)
        self.assertEqual(s.page, "settings")
        s.direct()
        self.assertEqual(s.engine, spec.PILOT)
        self.assertIsNone(self.ui.task_planner(s))

    def test_speech_setup_is_available_even_if_the_planner_is_offline(self):
        s = self.s
        self.assertTrue(s.use_planner(EXAMPLE))
        for offline in (False, True):
            s.planner_missing = offline
            setup = ["freefall", "speech-model", "install", "canary:180m-flash"]
            self.assertIsNone(self.ui.launch_planner(s, setup))
            self.assertEqual(s.local_planner, EXAMPLE)
            with self.assertRaises(ValueError):
                self.ui.launch_planner(s, ("freefall", "run", "--dry-run"))

    def test_paused_protected_choice_cannot_resume_on_another_binding(self):
        s = self.s
        target = protected.Checked(protected.CHAT.server, protected.CHAT.url, protected.CHAT.model, "ab"*16)
        self.assertTrue(s.use_planner(target))
        self.current.return_value = "cd"*16
        s.direct()
        self.assertEqual(preference.selection(), (target, "local"))
        s.provider.get.return_value = ""
        s.auto_setup = Mock()
        s.choose_planner()
        s.auto_setup.assert_called_once()
        self.assertIsNone(s.local_planner)
        self.assertIsNone(preference.load())
        self.assertEqual(s.paused_planner, target)
        s.runner.assert_not_called()

    def test_one_launch_preview_overrides_and_then_restores_saved_preference(self):
        s = self.s
        self.assertTrue(s.use_planner(EXAMPLE))
        other = Target("ollama", default_url("ollama"), "preview")
        s.use_planner(other, "task")
        self.assertEqual(s.local_planner, other)
        self.assertEqual(preference.load(), EXAMPLE)
        s.run(command("pilot", other), "fixture", Mock())
        self.assertEqual(s.runner.call_args.kwargs["local_planner"], other)
        s.done(0)
        self.assertEqual(s.local_planner, EXAMPLE)
        s.use_planner(other, "live")
        s.go("settings")
        self.assertEqual(s.local_planner, EXAMPLE)
        self.assertEqual(preference.load(), EXAMPLE)

    def test_unavailable_or_invalid_profile_never_downgrades_a_task_to_an_unbound_run(self):
        s = self.s
        target = protected.checked(protected.CHAT, "ab" * 16)
        self.assertTrue(s.use_planner(target))
        self.current.return_value = None
        self.ui.load_planner(s)
        self.assertTrue(self.ui.planner_problem(s))
        with self.assertRaisesRegex(ValueError, "Planner unavailable"):
            self.ui.task_planner(s)
        s.run(command("live", target), "fixture", Mock())
        s.runner.assert_not_called()
        s.note.assert_called_with(self.ui.planner_error(), self.ui.WARN)
        self.file.write_text('{"allow_hosted":true}', encoding="utf-8")
        self.ui.load_planner(s)
        s.run(["pilot", "--text", "Describe the region"], "fixture", Mock())
        s.runner.assert_not_called()
        self.assertTrue(s.planner_invalid)
        # A local read-only question never requires a bound planner.
        self.assertIsNone(self.ui.launch_planner(s, ["live", "--text", "Where is Save?"]))
        s.direct()
        self.assertFalse(s.planner_invalid)
        self.assertFalse(self.file.exists())

    def test_failed_write_or_removal_does_not_change_active_choice(self):
        s = self.s
        s.use_planner(EXAMPLE)
        with patch.object(preference, "save", side_effect=ValueError("private")):
            s.direct()
            self.assertFalse(s.use_planner(Target("ollama", default_url("ollama"), "other")))
        self.assertEqual(s.local_planner, EXAMPLE)
        self.assertEqual(preference.load(), EXAMPLE)
        self.assertNotIn("private", str(s.note.call_args))

    def test_persisted_selection_and_unbound_launch_cannot_be_mixed(self):
        s = self.s
        s.use_planner(EXAMPLE)
        self.assertEqual(self.ui.task_planner(s), EXAMPLE)
        with self.assertRaises(ValueError):
            self.ui.launch_planner(s, ["pilot", "--text", "Describe the region"])
        s.engine = spec.NATIVE
        with self.assertRaises(ValueError):
            self.ui.task_planner(s)
        self.assertEqual(s.local_planner, EXAMPLE)
        self.assertIsNone(self.ui.launch_planner(s, ["live", "--text", 'Where is "Save"?']))
        self.assertIsNone(self.ui.launch_planner(s, ["companion", "status"]))
        s.runner.assert_not_called()

    def test_manual_recheck_of_a_saved_custom_url_blocks_until_success_without_switching(self):
        from skydive_pipeline.studio_local_model import LocalModelDialog
        from test_studio_local_model import payload, profile
        s = self.s
        self.assertTrue(s.use_planner(EXAMPLE))
        d = LocalModelDialog.__new__(LocalModelDialog)
        d.s, d.closing = s, False
        d.results = (Mock(), Mock())
        for field in ("select_server", "url", "model", "lock", "say", "save", "remember", "live", "pilot"):
            setattr(d, field, Mock())
        d._restore_saved()
        d.select_server.assert_called_once_with(EXAMPLE.server)
        d.url.set.assert_called_once_with(EXAMPLE.url)
        d.model.set.assert_called_once_with(EXAMPLE.model)
        def recheck(ok, stopped=False):
            d.job, d.checked = Mock(stopping=stopped), None
            d.target, d.query = Mock(return_value=EXAMPLE), EXAMPLE
            d.scratch = tempfile.TemporaryDirectory()
            if ok:
                (Path(d.scratch.name) / "profile.toml").write_bytes(profile(EXAMPLE))
            d.output = payload(EXAMPLE) if ok else '{"error":"unreachable"}'
            d.finish(0 if ok else 1)
        recheck(False, stopped=True)
        self.assertFalse(s.planner_missing)
        recheck(False)
        self.assertTrue(s.planner_missing)
        with self.assertRaises(ValueError):
            self.ui.launch_planner(s, command("live"))
        self.assertIsNone(preference.load())
        self.assertEqual(preference.state(), (EXAMPLE, None, True))
        s.direct()
        self.ui.load_planner(s)
        self.assertIsNone(self.ui.task_planner(s))
        s.provider.get.return_value = ""
        s.local_server = Mock()
        s.choose_planner()
        s.local_server.assert_called_once()
        self.assertIsNone(s.local_planner)
        recheck(False)
        self.assertTrue(s.planner_recheck)
        recheck(True)
        self.assertFalse(s.planner_missing)
        self.assertEqual(preference.state(), (EXAMPLE, "local", False))
        s.choose_planner()
        self.assertEqual(self.ui.task_planner(s), EXAMPLE)
        self.assertEqual(s.page, "settings")
        s.runner.assert_not_called()


class EnvironmentTests(unittest.TestCase):
    def test_only_exact_profile_and_fixed_local_decider_can_launch(self):
        for action in ("live","pilot"):
            args = command(action)
            for forbidden in ("--allow-hosted","--watch","--ground","--prepare-direct","--provider",
                              "--decider",OPTION,"--provider=vllm:other","--ground=other",
                              "--watch=other","--decider=skyuse",OPTION+"=http://127.0.0.1:8000/v1"):
                with self.subTest(flag=forbidden,action=action),self.assertRaises(ValueError):
                    job_environment((*args,forbidden,"other"),EXAMPLE)
            for old,new in (("local","skyuse"),(EXAMPLE.provider,"other:model"),(EXAMPLE.url,"http://127.0.0.1/v1"),
                            (action,"native")):
                with self.subTest(new=new),self.assertRaises(ValueError):
                    job_environment(tuple(new if part==old else part for part in args),EXAMPLE)

    def test_no_inherited_keys_configuration_or_auth_proxy(self):
        fake = {"OPENAI_COMPATIBLE_API_KEY":"fixture","HTTP_PROXY":"fixture","HTTPS_PROXY":"fixture",
                "ALL_PROXY":"fixture","FREEFALL_VLLM_BASE_URL":"fixture","FREEFALL_PROVIDER":"fixture",
                "FREEFALL_FALLBACK":"fixture","HF_TOKEN":"fixture","SSL_CERT_FILE":"fixture",
                MARKER:"foreign","SKYUSE_STUDIO_WRAPPER":"other"}
        for action in ("live","pilot"):
            with patch.dict(os.environ,fake), patch.object(studio_process.subprocess,"Popen",side_effect=OSError) as child:
                with self.assertRaises(OSError):
                    studio_process.Runner(command(action),local_planner=EXAMPLE)
                env=child.call_args.kwargs["env"]
                self.assertFalse((set(fake)-{MARKER,"SKYUSE_STUDIO_WRAPPER"}) & env.keys())
                self.assertEqual(env["SKYUSE_STUDIO_WRAPPER"],"1")
                self.assertEqual(json.loads(env[MARKER]),[action,EXAMPLE.provider,EXAMPLE.url])
                self.assertEqual(env["HF_HUB_OFFLINE"],"1")

    def test_unrelated_launch_never_inherits_a_stale_choice(self):
        with patch.dict(os.environ,{MARKER:"old"}), patch.object(studio_process.subprocess,"Popen",side_effect=OSError) as child:
            with self.assertRaises(OSError):
                studio_process.Runner(["windows"])
            self.assertNotIn(MARKER,child.call_args.kwargs["env"])

    @unittest.skipUnless(DISPLAY, "Synthetic companion installation in a private container only")
    def test_real_launcher_forwards_identity_after_consuming_its_signal_flag(self):
        import shutil
        import site
        import tempfile
        import skyuse_companion as launcher
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            script=home / "scripts" / "skyuse_companion.py"
            script.parent.mkdir()
            shutil.copyfile(ROOT / "scripts" / script.name,script)
            for module in ("skyuse_profiles.py", "skyuse_studio.py"):
                shutil.copyfile(ROOT / "scripts" / module, script.parent / module)
            src=launcher.source_dir(home)
            src.mkdir(parents=True)
            (src / "pyproject.toml").write_text("[project]\n",encoding="utf-8")
            (src / "skyuse-runtime.json").write_text("{}",encoding="utf-8")
            cfg=dict(enabled=True,format=1,venv="a"*16,snapshot=launcher.options(home)[1])
            python=launcher.python_path(home,cfg)
            python.parent.mkdir(parents=True)
            python.symlink_to(sys.executable)
            launcher.manifest(home).write_text(json.dumps(cfg),encoding="utf-8")
            # The disposable bin/python symlink lacks pyvenv.cfg. Restore only the
            # image's installed dependencies alongside the two test source roots.
            code=f"""import sys, os
sys.path[:0] = {[str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src"), *site.getsitepackages()]!r}
assert "SKYUSE_STUDIO_WRAPPER" not in os.environ
assert "HTTP_PROXY" not in os.environ and "VLLM_API_KEY" not in os.environ
import skyuse_live, skyuse_pilot
from skydive_pipeline.companion_live import prepare
try:
    cfg = (prepare(skyuse_live.arguments(sys.argv[1:]))[0] if __file__.endswith('skyuse_live.py')
           else skyuse_pilot.config(skyuse_pilot.arguments(sys.argv[1:])))
except skyuse_pilot.Halt as error:
    if error.__context__:
        raise error.__context__ from None
    raise
print(cfg.base_url('vllm'),cfg.provider,cfg.decider)
"""
            for action in ("pilot","live"):
                (script.parent / f"skyuse_{action}.py").write_text(code,encoding="utf-8")
                cmd=[sys.executable,*launcher.FLAGS,str(script),*command(action)]
                with patch.object(studio_process,"command",return_value=cmd), \
                     patch.dict(os.environ,{"VLLM_API_KEY":"fixture","HTTP_PROXY":"fixture"}):
                    runner=studio_process.Runner(command(action),local_planner=EXAMPLE)
                out,err=[],[]
                while True:
                    kind,part=runner.events.get(timeout=15)
                    if kind=="done":
                        self.assertEqual(part,0,err)
                        break
                    if kind=="out":
                        out.append(part)
                    else:
                        err.append(part)
                self.assertEqual("".join(out).strip(),f"{EXAMPLE.url} {EXAMPLE.provider} local")


@unittest.skipUnless(importlib.util.find_spec("freefall"),"requires optional companion")
class BindingTests(unittest.IsolatedAsyncioTestCase):
    def config(self,args):
        import skyuse_live, skyuse_pilot
        from skydive_pipeline.companion_live import prepare
        if args[0]=="live":
            return prepare(skyuse_live.arguments(args[1:]))[0]
        return skyuse_pilot.config(skyuse_pilot.arguments(args[1:]))

    async def test_all_presets_live_and_pilot_ignore_existing_configuration(self):
        from freefall.providers import get_provider
        for action in ("live","pilot"):
            for name in SERVERS:
                target = Target(name, default_url(name),EXAMPLE.model)
                args = command(action,target)
                env = environment(args,target)
                with self.subTest(server=name,action=action), patch.dict(os.environ,env,clear=True), \
                     patch("freefall.config.load_config",side_effect=AssertionError("Read a user profile")):
                    cfg=self.config(args)
                    self.assertEqual(cfg.provider,target.provider)
                    self.assertTrue(cfg.dry_run)
                    self.assertTrue(cfg.confirmations)
                    self.assertFalse(cfg.drive_allowed or cfg.key_envs or cfg.fallback or cfg.allowed_providers)
                    self.assertFalse(cfg.grounder or cfg.pointer or cfg.mcp_servers or cfg.browser_lane)
                    self.assertEqual(cfg.decider,"local")
                    planner=get_provider(cfg.provider,cfg)
                    self.assertEqual(planner.base_url,target.url)
                    self.assertNotIn("authorization",planner.headers())
                    self.assertEqual(planner.model,target.model)
                    cfg.base_urls[name]="https://example.invalid"
                    with self.assertRaises(ValueError):
                        cfg.base_url(name)

    async def test_conflicting_inputs_fail_before_capture(self):
        from skyuse_pilot import Halt
        for action in ("live","pilot"):
            args=command(action)
            base=environment(args)
            for env in ({},{**base,MARKER:"wrong"},{**base,"FREEFALL_VLLM_BASE_URL":"https://example.invalid"}):
                with self.subTest(action=action),patch.dict(os.environ,env,clear=True),redirect_stderr(io.StringIO()):
                    with self.assertRaises((Halt,SystemExit)):
                        self.config(args)
            with patch.dict(os.environ,base,clear=True),redirect_stderr(io.StringIO()):
                changes=[("--decider","skyuse"),("--provider","vllm:different"),(OPTION,"http://127.0.0.1:80/v1")]
                changes+= [("--allow-hosted",)] if action=="pilot" else [("--watch","test"),("--ground","test")]
                for more in changes:
                    with self.subTest(more=more),self.assertRaises((Halt,SystemExit)):
                        self.config((*args,*more))
                with self.assertRaises((Halt,SystemExit)):
                    self.config(args[:-2])

    async def test_live_followup_uses_preserved_binding_without_granting_control(self):
        import skyuse_live
        from skydive_pipeline.companion_live import request_options
        args=command("live")
        with patch.dict(os.environ,environment(args),clear=True):
            parsed=skyuse_live.arguments(args[1:])
            first=request_options(parsed,"First")
            second=request_options(parsed,"Second")
            self.assertEqual(request_target(first),EXAMPLE)
            self.assertEqual(request_target(second),EXAMPLE)
            self.assertFalse(second.allow_hosted or second.live or second.activate)
            second.studio_live=False
            with self.assertRaises(ValueError):
                request_target(second)

    @unittest.skipUnless(DISPLAY, "Synthetic window in test container only")
    async def test_real_brain_receives_crop_and_only_checked_planner(self):
        import asyncio
        import tempfile
        from PIL import Image
        import skyuse_live, skyuse_pilot
        from freefall.providers import get_provider
        from skydive_pipeline.companion_live import request_options
        from skydive_pipeline.companion_guide import Guide
        from test_pilot import Window
        calls=[]
        async def answer(adapter,messages,*args,**kwargs):
            image,=kwargs["images"]
            with Image.open(io.BytesIO(image.jpeg)) as tile:
                calls.append((adapter.model,adapter.base_url,tile.size))
            yield 'done "Visible"\n'
        for action in ("pilot","live"):
            window=Window()
            window.live=Mock(history=[])
            args=list(command(action))
            args[2]=window.state["window"]
            args[4:8]=["10","20","240","160"]
            with tempfile.TemporaryDirectory() as tmp, \
                 patch.dict(os.environ,{**environment(args),"HOME":tmp,"USERPROFILE":tmp},clear=True):
                cfg=self.config(args)
                if action=="live":
                    parsed=skyuse_live.arguments(args[1:])
                    portal=Guide(window,request_options(parsed,parsed.text))
                else:
                    portal=skyuse_pilot.Portal(window,skyuse_pilot.arguments(args[1:]))
                adapter=get_provider(cfg.provider,cfg)
                with patch.object(type(adapter),"stream",answer):
                    receipt=await asyncio.wait_for(portal.run(cfg,"Example"),6)
                self.assertEqual(receipt["outcome"],"completed",receipt)
                self.assertEqual(receipt["applied"],0)
                self.assertEqual(window.rows,[])
        self.assertEqual(calls,[(EXAMPLE.model,EXAMPLE.url,(240,160))]*2)

    @unittest.skipUnless(DISPLAY, "Own loopback server in the network-disabled test container only")
    async def test_real_adapter_uses_one_loopback_path_and_never_follows_redirects(self):
        import asyncio
        from freefall.providers import Message, get_provider
        from freefall.providers.base import ProviderError
        from freefall.providers._http import aclose_all
        from freefall.local_model import number_card
        requests=[]
        async def handler(reader,writer):
            head=(await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
            headers={k.lower():v.strip() for h in head[1:] if ":" in h for k,v in [h.split(":",1)]}
            payload=await reader.readexactly(int(headers.get("content-length",0)))
            requests.append((head[0],headers,json.loads(payload or b"{}")))
            if len(requests)==2:
                response=b"HTTP/1.1 307 Temporary Redirect\r\nLocation: /wrong\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            else:
                body=b'data: {"choices":[{"delta":{"content":"1234"}}]}\n\ndata: [DONE]\n\n'
                response=(f"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: {len(body)}\r\n"
                          "Connection: close\r\n\r\n").encode()+body
            writer.write(response)
            await writer.drain()
            writer.close()
            await writer.wait_closed()
        async with await asyncio.start_server(handler,"127.0.0.1",0) as listener:
            port=listener.sockets[0].getsockname()[1]
            target=Target("vllm",f"http://127.0.0.1:{port}/sandbox/v1","test")
            args=command("live",target)
            with patch.dict(os.environ,environment(args,target),clear=True):
                cfg=self.config(args)
                planner=get_provider(cfg.provider,cfg)
                try:
                    async def request():
                        return "".join([v async for v in planner.stream([Message("user","Read four digits")],
                                                    images=[number_card("1234")],max_tokens=10)])
                    async with asyncio.timeout(4):
                        self.assertEqual(await request(),"1234")
                        with self.assertRaises(ProviderError):
                            await request()
                finally:
                    await aclose_all()
        self.assertEqual(len(requests),2)
        for route,headers,body in requests:
            self.assertEqual(route,"POST /sandbox/v1/chat/completions HTTP/1.1")
            self.assertNotIn("authorization",headers)
            self.assertNotIn("cookie",headers)
            self.assertEqual(body["model"],"test")
            self.assertTrue(body["stream"])


@unittest.skipUnless(DISPLAY,"Synthetic Xvfb only")
class StudioAdoptionTests(unittest.TestCase):
    def setUp(self):
        import skyuse_studio as studio
        self.addCleanup(i18n.set_language,i18n.language())
        i18n.set_language("en")
        self.root=studio.tk.Tk()
        self.errors=[]
        self.root.report_callback_exception=lambda *e:self.errors.append(e)
        self.job=Mock(stopping=False,tty=None,terminal=False,events=queue.SimpleQueue())
        self.runner=Mock(return_value=self.job)
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(preference, "path", return_value=tmp / "studio-planner.json"))
        self.s=studio.Studio(self.root,platform="win32",auto_status=False,runner=self.runner)
        self.s.companion={"enabled":True}
        self.s.provider.set("previous:planner")
        self.s.decider.set("previous:decision")
        self.s.hosted.set(True)
        self.s.ask=Mock(return_value=True)
        self.s.page="settings"
        self.s.render()
        self.root.update()
        self.s.server_button.invoke()
        self.d=self.s.server_dialog
        self.d.select_server(EXAMPLE.server)
        self.d.url.set(EXAMPLE.url)
        self.d.model.set(EXAMPLE.model)
        self.root.update()

    def tearDown(self):
        if self.s.job:
            self.done(0)
        if self.s.server_dialog:
            self.s.server_dialog.close()
        if not self.s.saved_planner:
            self.assertEqual(self.s.provider.get(),"previous:planner")
            self.assertEqual(self.s.decider.get(),"previous:decision")
        self.root.destroy()
        self.assertFalse(self.errors,self.errors)

    def passed(self):
        from test_studio_local_model import payload,profile
        self.d.check.invoke()
        tmp=self.job.home=Path(self.runner.call_args.kwargs["local_home"])
        (tmp/"profile.toml").write_bytes(profile(EXAMPLE))
        self.job.events.put(("out",payload(EXAMPLE)))
        self.job.events.put(("done",0))
        end=time.monotonic()+2
        while self.d.job and time.monotonic()<end:
            self.root.update()
            time.sleep(.005)
        self.assertEqual(self.d.checked,EXAMPLE)
        self.assertFalse(tmp.exists())
        self.runner.reset_mock()

    def done(self,code):
        self.job.events.put(("out",'{"outcome":"completed","reason":"local_profile_changed"}\n'))
        self.job.events.put(("done",code))
        end=time.monotonic()+2
        while self.s.job and time.monotonic()<end:
            self.root.update()
            time.sleep(.005)
        self.assertIsNone(self.s.job)
        self.assertEqual(self.s.local_planner, self.s.saved_planner)

    def test_save_button_stays_in_settings_and_shows_the_same_choice_in_task_and_live(self):
        self.assertFalse(self.d.remember.enabled)
        self.passed()
        self.assertTrue(self.d.remember.enabled)
        self.d.remember.invoke()
        self.root.update()
        self.assertIsNone(self.s.server_dialog)
        self.assertEqual(self.s.page, "settings")
        self.assertTrue(self.s.plan_button.active)
        self.assertFalse(self.s.direct_button.active)
        self.assertIn("vision-v1", self.s.planner_label["text"])
        self.assertEqual(self.s.planner_detail["text"], EXAMPLE.url)
        self.assertFalse(self.s.hosted.get())
        self.assertEqual(preference.load(), EXAMPLE)
        self.runner.assert_not_called()
        for page in ("task", "live"):
            self.s.go(page)
            self.root.update()
            self.assertIn("vision-v1", self.s.planner_label["text"])
            self.assertIn(EXAMPLE.url, self.s.planner_label["text"])
            self.assertTrue(self.s.planner_reset.enabled)
        self.s.live.bind(WINDOW,(960,600),REGION)
        self.s.live.submit()
        self.assertEqual(self.runner.call_args.kwargs["local_planner"], EXAMPLE)
        self.done(0)
        self.assertEqual(self.s.local_planner, EXAMPLE)

    def test_unchecked_or_edited_target_cannot_be_chosen(self):
        self.d.use("live")
        self.assertIsNone(self.s.local_planner)
        self.passed()
        self.d.model.set("another")
        self.assertFalse(self.d.live.enabled or self.d.pilot.enabled or self.d.remember.enabled)
        self.d.use("task")
        self.assertIsNone(self.s.local_planner)
        self.runner.assert_not_called()

    def test_expired_binding_fails_before_live_consent_and_preserves_device(self):
        self.passed()
        self.d.remember.invoke()
        self.s.go("live")
        self.root.update()
        self.s.live.bind(WINDOW,(960,600),REGION)
        self.s.live.device = 3
        self.s.planner_missing = True
        self.s.ask.reset_mock()
        self.s.live.submit()
        self.s.ask.assert_not_called()
        self.runner.assert_not_called()
        self.assertEqual(self.s.live.device, 3)

    def test_live_uses_one_profile_after_review_and_resets_after_error(self):
        self.passed()
        self.s.live.apply.set(True)
        self.d.live.invoke()
        self.assertFalse(self.s.live.apply.get() or self.s.hosted.get())
        self.assertEqual(self.s.page,"live")
        self.runner.assert_not_called()
        self.s.live.bind(WINDOW,(960,600),REGION)
        self.s.ask.return_value=False
        self.s.live.submit()
        self.runner.assert_not_called()
        review=self.s.ask.call_args.args[1]
        self.assertIn(EXAMPLE.url,review)
        self.assertIn(EXAMPLE.provider,review)
        self.assertIn("no fallback",review)
        self.s.ask.return_value=True
        self.s.live.submit()
        self.assertEqual(self.runner.call_args.kwargs["local_planner"],EXAMPLE)
        args=self.runner.call_args.args[0]
        self.assertIn(OPTION,args)
        self.assertNotIn("--apply",args)
        self.assertNotIn("--watch",args)
        self.assertNotIn("--activate",args)
        self.assertNotIn("--mic",args)
        self.assertNotIn("previous:decision",args)
        self.assertFalse(self.s.planner_reset.enabled)
        self.done(1)
        self.assertIn("Local connection changed",self.s.status["text"])

    def test_pilot_fixed_to_private_region_no_hosted_consent(self):
        self.passed()
        self.d.pilot.invoke()
        self.assertEqual((self.s.engine,self.s.source,self.s.mode),(spec.PILOT,spec.TEXT,spec.DRY))
        self.assertFalse(self.s.hosted.get())
        self.s.bind_window(WINDOW,(960,600),REGION)
        self.s.editor.insert("1.0","Describe the region")
        self.s.start()
        self.runner.assert_called_once()
        cmd=self.runner.call_args.args[0]
        self.assertIn(EXAMPLE.provider,cmd)
        self.assertNotIn("--allow-hosted",cmd)
        self.assertNotIn("--live",cmd)
        self.assertIn(EXAMPLE.url,self.s.ask.call_args.args[1])
        self.assertEqual(self.runner.call_args.kwargs["local_planner"],EXAMPLE)
        self.assertFalse(self.s.planner_reset.enabled)
        self.done(0)

    def test_reset_or_leaving_page_discards_binding_and_does_not_run(self):
        self.passed()
        self.d.live.invoke()
        self.s.go("live")
        self.assertEqual(self.s.local_planner,EXAMPLE)
        self.s.live.activate.set(True)
        self.s.planner_reset.invoke()
        self.assertIsNone(self.s.local_planner)
        self.assertFalse(self.s.live.activate.get())
        self.s.use_planner(EXAMPLE,"task")
        self.s.select("engine",spec.NATIVE)
        self.assertIsNone(self.s.local_planner)
        self.s.use_planner(EXAMPLE,"live")
        self.s.go("tutorial")
        self.assertIsNone(self.s.local_planner)
        self.s.use_planner(EXAMPLE,"task")
        self.s.mode=spec.LIVE
        self.s.activate.set(True)
        self.s.go("tutorial")
        self.assertEqual(self.s.mode,spec.DRY)
        self.assertFalse(self.s.activate.get())
        self.runner.assert_not_called()
