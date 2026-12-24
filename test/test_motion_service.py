"""Exercise text and motion on one endpoint with a synthetic loopback fixture."""
from contextlib import contextmanager, redirect_stdout
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io,json,os
from pathlib import Path
import sys,tempfile,threading,unittest
from types import SimpleNamespace
from unittest.mock import patch

SRC=Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(SRC))
import setup_model
import skytools
from skydive_pipeline.motion_service import motion_advisor
from skydive_pipeline.connection import require_input
from skydive_pipeline.task import Task
from skydive_pipeline.inference import live_schedule
from skydive_pipeline.config import Settings,CustomDecision


@contextmanager
def local_service():
    requests=[]
    class Service(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path,self.headers.get("Authorization"),data))
            index=int("hidden" in data["context"])
            probs=[.01]*len(data["options"])
            probs[index]=1-.01*(len(probs)-1)
            raw=json.dumps(dict(model="local",checkpoint="v1",type="choice",
                choice=data["options"][index],choice_index=index,probabilities=probs)).encode()
            self.send_response(200)
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
    with ThreadingHTTPServer(("127.0.0.1",0),Service) as http:
        t=threading.Thread(target=http.serve_forever,args=(.05,),daemon=True)
        t.start()
        try:yield f"http://127.0.0.1:{http.server_port}",requests
        finally:http.shutdown();t.join()


class Motion(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,SKYUSE_MOTION_CONFIG=str(self.root/"motion.json"),
                       SKYUSE_MODEL_CONFIG=str(self.root/"vision.json"),
                       TEST_MOTION_AUTH="test-only")
        env.start()
        self.addCleanup(env.stop)

    def cli(self,*argv):
        with patch.object(sys,"argv",["setup_model.py",*argv]),redirect_stdout(io.StringIO()) as out:
            setup_model.main()
        return out.getvalue()

    def test_one_file_and_no_credential_persistence(self):
        with local_service() as (url,received):
            old=self.root/"motion.json"
            old.write_bytes(b"old")
            self.cli("model","--protocol","decide","--url",url,"--name","local","--checkpoint","v1",
                     "--parallel","12","--stagger-ms","90","--latency-target-ms","500",
                     "--token-env","TEST_MOTION_AUTH")
            cfg=Settings.load()
            self.assertEqual(live_schedule(cfg)["parallel"],12)
            self.assertEqual(received,[])
            self.assertNotIn("test-only",(self.root/"vision.json").read_text())
            self.assertIn("2/2",self.cli("check"))
            self.assertEqual(len(received),2)
            result=Task("Neutral task",cfg).assess_text("A rectangle is visible.","Inspect the rectangle")
            self.assertTrue(result["advisory"])
            self.assertEqual(result["model_input"],"text")
            with self.assertRaises(ValueError):require_input(cfg,"image")
            for path,auth,data in received:
                self.assertEqual(path,"/v1/decide")
                self.assertEqual(auth,"Bearer test-only")
                self.assertEqual(set(data),{"type","context","question","options"})
                self.assertNotIn("data:image",str(data))
            self.cli("model","--automatic")
            self.assertFalse((self.root/"vision.json").exists())
            self.assertEqual(old.read_bytes(),b"old")

    def test_only_local_numeric_endpoints(self):
        for url in ("https://example.net","http://localhost:9000","http://127.0.0.1:42/api",
                    "http://127.0.0.1:9@site:90","http://127.0.0.1:65536","http://127.0.0.1:0"):
            with self.assertRaises(ValueError):CustomDecision(protocol="decide",url=url,model="x")
        with self.assertRaises(ValueError):
            self.cli("model","--protocol","decide","--url","http://127.0.0.1:8022","--name","x","--allow-remote-images")
        self.assertFalse((self.root/"vision.json").exists())

    def test_endpoint_schema_is_outside_mcp(self):
        schema=skytools.specs.get("control")
        if not schema:self.skipTest("Read-only backend")
        props=schema[1]["properties"]
        self.assertEqual(props["model_input"]["enum"],["image","motion_facts"])
        for key in ("url","model","token_env","checkpoint","auth","callback","token_file"):
            self.assertNotIn(key,props)

    def test_wrong_checkpoint_and_missing_key_fail_closed(self):
        with local_service() as (url,received):
            task=SimpleNamespace(goal="Align the marker")
            facts=dict(axis="horizontal",marker_visible=False)
            for cfg in (dict(checkpoint="other"),dict(token_env="TEST_MOTION_MISSING")):
                service=CustomDecision(protocol="decide",url=url,model="local",**cfg)
                with self.assertRaises(RuntimeError):
                    motion_advisor(Settings(decision=service)).choose(task,{"A0":"Turn towards marker"},facts)
            self.assertEqual(len(received),1)

    def test_one_systemone_endpoint_no_image_and_no_second_auth(self):
        self.cli("model","--protocol","systemone","--url","http://127.0.0.1:8123/v1",
                 "--name","local","--token-env","TEST_MOTION_AUTH","--parallel","8")
        cfg=Settings.load()
        self.assertFalse((self.root/"motion.json").exists())
        self.assertEqual(cfg.live.parallel,8)
        self.assertIs(require_input(cfg,"image"),require_input(cfg,"motion_facts"))
        task=SimpleNamespace(goal="Align the marker")
        facts=dict(axis="horizontal",marker_visible=True,motion_target=True,relative_to_marker="RIGHT")
        answer=dict(choice="A0",confidence=.97,probabilities={"WAIT":.02,"STOP":.01,"A0":.97})
        with patch("skydive_pipeline.text_choice.post",return_value={
                "model":"local","answers":{"control":answer}}) as send:
            advisor=motion_advisor(cfg)
            self.assertEqual(advisor.choose(task,{"TRUSTED":"Move right"},facts)["choice"],"TRUSTED")
            endpoint,path,payload=send.call_args.args
            self.assertEqual(path,"/v1/systemone")
            self.assertEqual(endpoint.token_env,"TEST_MOTION_AUTH")
            self.assertEqual(payload["images"],[])
            self.assertNotIn("data:image",str(payload))
            for value in (0.,float("nan"),True):
                answer["confidence"]=value
                with self.assertRaises(ValueError):advisor.choose(task,{"A0":"Move"},facts)
    def test_no_remote_motion_or_text(self):
        for protocol in ("systemone","openai"):
            ep=CustomDecision(url="https://example.net",model="test",allow_remote_images=True,protocol=protocol)
            cfg=Settings(decision=ep)
            with self.assertRaises(ValueError):motion_advisor(cfg)
            with self.assertRaises(ValueError):Task("Goal",cfg).assess_text("A","B")

if __name__=="__main__":unittest.main()
