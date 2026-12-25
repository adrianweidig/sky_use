"""One checked planner per explicit Studio job. Tests use neutral in-memory and loopback fixtures."""
from contextlib import redirect_stderr
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import sys
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / "scripts"))
from skydive_pipeline import studio_commands as spec, studio_i18n as i18n, studio_process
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
        self.assertIsNone(self.s.local_planner)

    def test_unchecked_or_edited_target_cannot_be_chosen(self):
        self.d.use("live")
        self.assertIsNone(self.s.local_planner)
        self.passed()
        self.d.model.set("another")
        self.assertFalse(self.d.live.enabled or self.d.pilot.enabled)
        self.d.use("task")
        self.assertIsNone(self.s.local_planner)
        self.runner.assert_not_called()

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
