"""Offline checks for provider selection, scope, credentials and real adapter formats."""
import asyncio
from contextlib import redirect_stderr
import io
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch, Mock, AsyncMock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import skyuse_live
import skyuse_pilot
from skydive_pipeline import provider_routes as routes, provider_service as svc, studio_choices as choices
from skydive_pipeline import local_vision, studio_bound_planner as bound

IMAGE = ["live","--window","11.22","--region","20","20","400","300","--share-window",
         "--text","Welche Farbe hat das Dreieck?", "--image-provider","gemini:demo",
         "--share-image-questions","--decider","local"]
TASK = ["pilot","--window","11.22","--region","20","20","400","300","--text","Sortiere nach Preis",
        "--provider","codex:default","--allow-hosted","--decider","local","--studio-external"]


class Routing(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.f=Path(folder)/"prefs.json"
        self.enterContext(patch.object(routes,"_file",return_value=self.f))

    def test_defaults_are_local_and_only_choices_persist(self):
        self.assertEqual(routes.load(),dict.fromkeys(routes.PURPOSES,""))
        self.assertFalse(self.f.exists())
        settings=dict(text="codex:default",image="gemini:flash",window="")
        routes.save(settings)
        self.assertEqual(routes.load(),settings)
        for key in ("--allow-hosted","key","token","grant","secret"):
            self.assertNotIn(key,self.f.read_text())
        with self.assertRaises(ValueError):
            routes.save(dict(settings,key="secret"))
        self.assertEqual(routes.load(),settings)

    def test_only_named_providers(self):
        for bad in ("unknown:model","gemini:","codex:--exec","openai:https://example.invalid",
                    "openai:sk-invalid","gemini:AIza123456","gemini:../path","codex:a b","gemini:model?x"):
            with self.assertRaises(ValueError):
                routes.parse(bad)
        self.assertEqual(routes.parse("openrouter:google/gemini-3.1-flash-lite")[0],"openrouter")

    def test_explicit_selected_model_and_unchanged_scope(self):
        routes.save(dict(text="",image="gemini:demo",window="codex:default"))
        for args in (IMAGE,TASK):
            self.assertIsNone(choices.launch_planner(Mock(),args))
        for args in (IMAGE+["--apply"],IMAGE+["--full-access"],IMAGE+["--provider","vllm:demo"],
                     TASK+["--studio-local-url","http://127.0.0.1:8000/v1"],TASK+["--provider","other"]):
            with self.assertRaises(ValueError):
                routes.check_args(args)
        routes.save(dict(text="",image="",window=""))
        with self.assertRaises(ValueError):
            choices.launch_planner(Mock(),IMAGE)

    def test_cli_share_is_explicit_and_read_only(self):
        self.assertEqual(skyuse_live.arguments(IMAGE[1:]).image_provider,"gemini:demo")
        for candidate in (IMAGE+["--apply"], IMAGE+["--activate"], IMAGE+["--provider","vllm:test"],
                          [x for x in IMAGE if x!="--share-image-questions"],
                          ["Öffne Outlook" if x.startswith("Welche") else x for x in IMAGE]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                skyuse_live.arguments(candidate[1:])

    def test_no_cloud_on_direct_commands(self):
        routes.save(dict(text="",image="",window="codex:default"))
        s=Mock(engine="pilot",source="text",region=[0,0,500,500],preview_planner=None)
        for text in ("Öffne Outlook","Scrolle nach unten",'Klicke "Speichern"'):
            self.assertFalse(routes.window_request(s,text),text)
        self.assertEqual(routes.window_request(s,"Sortiere die Tabelle nach Datum"),"codex:default")

    def test_isolated_credentials(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY":"google-test","OPENAI_API_KEY":"another",
                                     "FREEFALL_GEMINI_BASE_URL":"https://example.invalid"}):
            self.assertEqual(routes.environment("gemini:demo")["GEMINI_API_KEY"],"google-test")
            self.assertNotIn("OPENAI_API_KEY",routes.environment("gemini:demo"))
            self.assertNotIn("GEMINI_API_KEY",routes.environment("codex:default"))
            self.assertNotIn("FREEFALL_GEMINI_BASE_URL",routes.environment("gemini:demo"))

    def test_key_required_before_capture(self):
        with patch.object(svc,"credential",return_value=None):
            with self.assertRaisesRegex(ValueError,"provider_key_missing"):
                svc.cloud_config("gemini:demo")
            with self.assertRaisesRegex(skyuse_pilot.Halt,"provider_unavailable"):
                skyuse_pilot.config(skyuse_pilot.arguments(["gemini:demo" if x=="codex:default" else x for x in TASK[1:]]))

    def test_planner_only_gets_selected_adapter(self):
        cfg=skyuse_pilot.config(skyuse_pilot.arguments(TASK[1:]))
        self.assertEqual((cfg.provider,cfg.decider,cfg.fallback),("codex:default","local",[]))
        launch=Mock()
        with patch.object(svc,"adapter",return_value="test-adapter") as adapter:
            bound.build_brain(launch,cfg,planning=True)
            self.assertEqual(launch.call_args.kwargs["model"],"test-adapter")
            adapter.assert_called_once_with("codex:default",advice=False,config=cfg)
            with self.assertRaises(ValueError):
                bound.build_brain(launch,cfg,provider="gemini:other",planning=True)


class Providers(unittest.IsolatedAsyncioTestCase):
    async def test_gemini_text_and_image_are_separate(self):
        from freefall.providers import gemini
        from PIL import Image
        calls=[]
        async def reply(url,**kwargs):
            calls.append((url,kwargs))
            yield {"candidates":[{"content":{"parts":[{"text":"Das Bild ist blau."}]}}]}
        jpeg=io.BytesIO()
        Image.new("RGB",(48,56),"blue").save(jpeg,"JPEG")
        with patch.object(svc,"credential",return_value="fake-key"),patch.object(gemini,"sse_json",reply), \
                patch.dict(os.environ, {"FREEFALL_GEMINI_BASE_URL":"https://example.invalid"}):
            self.assertTrue(await svc.text_answer("gemini:demo","Wie ist die Farbe?"))
            answer=await local_vision.answer(None,jpeg.getvalue(),"Welche Farbe?",external="gemini:demo")
        self.assertEqual(answer,"Das Bild ist blau.")
        self.assertTrue(all(u.startswith("https://generativelanguage.googleapis.com/") for u,_ in calls))
        self.assertEqual(calls[0][1]["headers"]["x-goog-api-key"],"fake-key")
        self.assertNotIn("image/jpeg",str(calls[0][1]["payload"]))
        self.assertIn("image/jpeg",str(calls[1][1]["payload"]))

    def test_registered_adapters_without_network(self):
        with patch.object(svc,"credential",return_value="fake-key"):
            for vendor in routes.KEYS:
                with self.subTest(vendor=vendor):
                    p=svc.adapter(vendor+":demo")
                    self.assertTrue(callable(p.stream))

    @unittest.skipUnless(sys.platform=="win32","Windows Codex bridge")
    async def test_codex_advice_has_no_dynamic_tools_or_input(self):
        from freefall.local_model import Message
        from freefall.providers import chatgpt as cli
        peer=Mock(closed=False)
        peer.request=AsyncMock(side_effect=[{"thread":{"id":"a"}},{"turn":{"id":"b"}}])
        events=asyncio.Queue()
        events.put_nowait({"method":"item/agentMessage/delta","params":{"delta":"Rot."}})
        events.put_nowait({"method":"turn/completed","params":{"turn":{"status":"completed"}}})
        peer.subscribe.return_value=events
        model=svc.adapter("codex:default")
        model._client=AsyncMock(return_value=peer)
        model.temp=Mock(name="empty-workdir")
        model.temp.name="empty-workdir"
        reply="".join([s async for s in model.stream([Message("system","Describe."),Message("user","Which colour?")])])
        self.assertEqual(reply.strip(),"Rot.")
        args=peer.request.await_args_list[0].args[1]
        self.assertTrue(args["ephemeral"])
        self.assertEqual(args["dynamicTools"],[])
        self.assertEqual(args["sandbox"],"read-only")
        self.assertNotIn(cli.TOOL_PREAMBLE,args["baseInstructions"])

    async def test_real_brain_uses_external_adapter_for_crop_only_in_dry_run(self):
        from test_pilot import Window
        from freefall.providers import gemini
        win=Window()
        events=[]
        async def service(url, **kw):
            events.append(kw["payload"])
            yield {"candidates":[{"content":{"parts":[{"text":"done\n"}]}}]}
        args=skyuse_pilot.arguments(["--window","22.10","--region","10","20","240","160",
             "--text","Inspect this screen","--provider","gemini:demo","--decider","local",
             "--allow-hosted","--studio-external"])
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ,{"USERPROFILE":home,"HOME":home}), \
             patch.object(svc,"credential",return_value="test"),patch.object(gemini,"sse_json",service):
            cfg=skyuse_pilot.config(args)
            result=await asyncio.wait_for(skyuse_pilot.Portal(win,args).run(cfg,"Fixture"),5)
        self.assertEqual(len(events),1,result)
        self.assertIn("image/jpeg",str(events[0]))
        self.assertEqual(result["applied"],0)
        self.assertFalse(win.rows)
