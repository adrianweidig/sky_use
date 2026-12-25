"""Read the same synthetic schema on every OS. Never connect to a real model or desktop."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import connection as link
from skydive_pipeline.config import Settings
from skydive_pipeline.motion_service import motion_advisor
from skydive_pipeline.task import Task,connection_status
from skydive_pipeline.transport import post,_headers,NoRedirect
from skydive_pipeline.text_choice import choose


class Contract(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=str(self.home)))
        for key in ("SKYUSE_DECISION_FILE","SKYUSE_MODEL_CONFIG","SKYUSE_TRUSTED_DECISION",link.ENV_KEY):
            os.environ.pop(key,None)
        self.enterContext(patch("socket.create_connection",side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen",side_effect=AssertionError("process")))
        self.enterContext(patch("skydive_pipeline.connection.time.time",return_value=2000.0))
        self.path=self.home/"io.github.adrianweidig.eclipse-vllm"/"decision.json"
        self.path.parent.mkdir()
        self.valid=dict(schema=1,state="ready",expires_at=2045,url="http://127.0.0.1:8101",
                 model="Cloudflare/clef-flash",protocol="systemone",auth_ref="none",
                 capabilities=["choice","text","image","motion_facts"])
        self.text=dict(url="http://127.0.0.1:8002",model="nemotron-decision",protocol="decide",
                       auth_ref="asus-engine",capabilities=["choice","text","motion_facts"])

    def publish(self,**changes):
        self.path.write_text(json.dumps({**self.valid,**changes}),encoding="utf-8")
        return Settings.load()

    def disabled(self,reason):
        settings=Settings.load()
        state=connection_status(settings)
        self.assertEqual(state["model_management"],"external")
        self.assertEqual(state["models"]["decision"]["state"],reason)
        self.assertEqual(state["state"],"native_ready")
        self.assertIsNone(settings.decision)
        with self.assertRaises(ValueError):Task("Choose",settings).assess(b"synthetic","Read")
        with self.assertRaises(ValueError):motion_advisor(settings)

    def test_studio_reports_binding_only_without_provider_details(self):
        from skyuse_companion import decision_status

        self.assertEqual(decision_status(), {"state":"missing"})
        self.publish()
        self.assertEqual(decision_status(), {"state":"ready","capabilities":sorted(self.valid["capabilities"])})
        self.publish(expires_at=1999)
        self.assertEqual(decision_status(), {"state":"expired"})
        self.publish(**{**self.text, "auth_ref":"none"})
        self.assertEqual(decision_status(), {"state":"ready","capabilities":["choice","motion_facts","text"]})
        custom = self.home/"SkyUse"/"model.json"
        custom.parent.mkdir()
        cfg = {"url":"http://127.0.0.1:8082","protocol":"openai","model":"test","token_env":"PRIVATE_TOKEN"}
        custom.write_text(json.dumps(cfg))
        self.assertEqual(decision_status(), {"state":"configured","capabilities":["choice","image","text"]})
        custom.write_text(json.dumps(dict(cfg, model="test:cloud")))
        self.assertEqual(decision_status(), {"state":"remote"})
        custom.write_text("invalid")
        self.assertEqual(decision_status(), {"state":"invalid"})

    def test_inactive_never_falls_back_to_old_motion_profile(self):
        old=self.home/"SkyUse"/"motion.json"
        old.parent.mkdir()
        old.write_text(json.dumps(self.text))
        self.disabled("missing")
        self.path.write_text('{"schema":1,"state":"off"}')
        self.disabled("off")
        self.publish(expires_at=2000)
        self.disabled("expired")
        self.assertEqual(json.loads(old.read_text()),self.text)

    def test_reject_invalid_contract_without_any_http(self):
        for changes in ({"schema":True},{"schema":2},{"state":"starting"},{"expires_at":2061},
                {"expires_at":2031.0},{"url":"http://127.0.0.1:8101/v1"},{"url":"http://localhost:8101"},
                {"url":"http://127.0.0.1:65536"},{"url":"https://external.invalid:443"},
                {"url":"http://127.0.0.1:8101@external.invalid:8101"},{"protocol":"openai"},
                {"capabilities":["choice","image"]},{"capabilities":["choice","text","text"]},
                {"capabilities":["choice","text","start"]},{"capabilities":"image"},
                {"token":"synthetic"},{"protocol":"decide"},{"model":"bad\nid"}):
            with self.subTest(changes=changes):
                self.publish(**changes)
                self.disabled("invalid")
        for raw in (b'{"schema":1,"schema":1,"state":"off"}',b'{"schema":1,"state":"off"}'+b" "*8192,
                    b"\xfe\xff",b"{",b"[]"):
            self.path.write_bytes(raw)
            self.disabled("invalid")

    def test_expiry_renewal_same_identity_and_replacement(self):
        cfg=self.publish(model="a-third-party-decision-model")
        ep=cfg.decision
        self.assertIsInstance(ep,link.PublishedDecision)
        self.assertIs(link.require_input(cfg,"image"),link.require_input(cfg,"motion_facts"))
        self.assertTrue(connection_status(cfg)["vision"])
        self.publish(model=ep.model,expires_at=2059,capabilities=list(reversed(self.valid["capabilities"])))
        link.assert_current(ep)
        for changes in (dict(model="other"),dict(url="http://127.0.0.1:8102"),
                        dict(capabilities=["choice","text"]),dict(expires_at=1999)):
            self.publish(**{**dict(model=ep.model),**changes})
            with self.assertRaises(link.BindingChanged):link.assert_current(ep)
            self.assertFalse(connection_status(cfg)["decision"])

    def test_off_during_request_discards_result_and_next_request(self):
        cfg=self.publish()
        def torn_down(*args,**kwargs):
            self.path.write_text('{"schema":1,"state":"off"}')
            return io.BytesIO(json.dumps(dict(model=cfg.decision.model,answers={})).encode())
        with patch("skydive_pipeline.transport.systemone_format",return_value="choices"), \
                patch("urllib.request.OpenerDirector.open",side_effect=torn_down) as send:
            for i in range(2):
                with self.assertRaises(link.BindingChanged):
                    post(cfg.decision,"/v1/systemone",dict(images=["dummy"],questions={}))
            self.assertEqual(send.call_count,1)

    def test_text_selection_works_without_vision_or_motion_capability(self):
        cfg=self.publish(model="plain-choice",capabilities=["choice","text"])
        self.assertFalse(connection_status(cfg)["vision"])
        with self.assertRaises(ValueError):motion_advisor(cfg)
        task=Task("Review a sample",cfg)
        with self.assertRaises(ValueError):task.assess(b"test","Click")
        answer=dict(choice="ACT",confidence=.96,probabilities=dict(ACT=.96,WAIT=.01,DONE=.01,
                                                                  REPLAN=.01,SAFETY_BLOCK=.01))
        with patch("skydive_pipeline.text_choice.post",return_value=dict(
                model="plain-choice",answers=dict(control=answer))) as send:
            a=task.assess_text("A square is selected","Read the label")
            self.assertEqual(a["state"],"ACT")
            self.assertTrue(a["advisory"])
            self.assertEqual(send.call_args.args[2]["images"],[])
            self.assertEqual(task.performed,0)

    def test_credential_pin_fails_closed(self):
        for patch_fields in (dict(url="http://127.0.0.1:8101"),dict(model="custom"),
                             dict(protocol="systemone"),dict(auth_ref="env:OTHER_VARIABLE")):
            self.publish(**{**self.text,**patch_fields})
            self.disabled("untrusted")
        cfg=self.publish(auth_ref="env:"+link.ENV_KEY)
        self.disabled("untrusted")
        os.environ["SKYUSE_TRUSTED_DECISION"]="http://127.0.0.1:8101|Cloudflare/clef-flash|systemone"
        os.environ[link.ENV_KEY]="fixture-secret"
        cfg=Settings.load()
        self.assertEqual(_headers(cfg.decision),dict(Authorization="Bearer fixture-secret"))
        self.assertNotIn("fixture-secret",json.dumps(connection_status(cfg)))
        self.publish(auth_ref="env:"+link.ENV_KEY,model="changed")
        with self.assertRaises(link.BindingChanged):_headers(cfg.decision)
        self.disabled("untrusted")
        self.assertIsNone(NoRedirect().redirect_request(None,None,307,"",{},"http://127.0.0.1:9999"))

    def test_nvidia_discovery_does_not_read_an_engine_key(self):
        with patch.object(sys,"platform","win32"):
            cfg=self.publish(**self.text)
            report=connection_status(cfg)
            self.assertEqual(report["model"],"nemotron-decision")
            self.assertFalse(report["vision"])
            self.assertEqual(report["models"]["decision"]["protocol"],"decide")
            with self.assertRaises(ValueError):link.require_input(cfg,"image")
            with self.assertRaises(RuntimeError):_headers(cfg.decision)
            key=self.home/"ASUS-Qwen4"/"secrets"/"engine.key"
            key.parent.mkdir(parents=True)
            key.write_text("test-only")
            response=dict(model="nemotron-decision",checkpoint=link.ASUS_CHECKPOINT,
                          type="choice",choice_index=1,choice="Wait",probabilities=[.01,.99])
            def reply(req,**opts):
                self.assertEqual(req.full_url,"http://127.0.0.1:8002/v1/decide")
                self.assertEqual(req.get_header("Authorization"),"Bearer test-only")
                return io.BytesIO(json.dumps(response).encode())
            with patch("urllib.request.OpenerDirector.open",side_effect=reply):
                self.assertEqual(choose(cfg.decision,"Test","Action?",["Move","Wait"])["choice"],"Wait")
                response["checkpoint"]="other"
                with self.assertRaises(RuntimeError):choose(cfg.decision,"Test","Action?",["Move","Wait"])

    def test_manual_connection_is_explicit_and_never_redirected(self):
        self.publish()
        config=self.home/"SkyUse"/"model.json"
        config.parent.mkdir()
        config.write_text(json.dumps(dict(protocol="decide",url="http://127.0.0.1:9001",model="local")))
        state=connection_status(Settings.load())["models"]["decision"]
        self.assertEqual((state["source"],state["model"],state["state"]),("manual","local","configured"))
        self.assertFalse(state["ready"])
        self.assertNotIn("image",state["capabilities"])
        config.write_text("{}")
        with self.assertRaises(ValueError):Settings.load()


if __name__=="__main__":unittest.main()
