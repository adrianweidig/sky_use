"""Round-trip the real choice transports against synthetic loopback services."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import decision_setup as setup
from skydive_pipeline.config import Settings


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, body):
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.send({"components":{"schemas":{"QuestionSpec":{"properties":{"choices":{}}}}}})

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, data))
        raw = json.dumps(data)
        red = "Current color: Red" in raw or self.server.stuck
        weights = [.95,.05] if red else [.05,.95]
        if self.path == "/v1/decide":
            self.send(dict(model="demo",choice_index=int(not red),choice="Red" if red else "Blue",
                           probabilities=weights, checkpoint="example"))
        else:
            answers = {"control":{"choice":"RED" if red else "BLUE","confidence":.95,
                                  "probabilities":dict(zip(("RED","BLUE"),weights))}}
            if self.path == "/v1/systemone":
                self.send(dict(model="demo",answers=answers))
            else:
                message = {"content":json.dumps({"answers":answers})}
                self.send(dict(model="demo",choices=[dict(message=message)]))


class DecisionSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"SkyUse/model.json"
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA":tmp.name}))
        os.environ.pop("SKYUSE_MODEL_CONFIG", None)
        self.server = HTTPServer(("127.0.0.1",0),Handler)
        self.server.requests = []
        self.server.stuck = False
        self.addCleanup(self.server.server_close)
        self.worker = threading.Thread(target=self.server.serve_forever,args=(.01,),daemon=True)
        self.worker.start()
        self.addCleanup(self.server.shutdown)
        self.url = "http://127.0.0.1:" + str(self.server.server_port)

    def test_real_choice_protocols_and_reset(self):
        for protocol in ("openai","systemone","decide"):
            before = setup.current()
            cfg = setup.candidate(self.url+"/v1","demo",protocol,
                                  checkpoint="example" if protocol=="decide" else "")
            suffix = "chat/completions" if protocol=="openai" else protocol
            self.assertEqual(setup.candidate(self.url+"/v1/"+suffix, "demo").protocol,protocol)
            setup.check(cfg)
            self.assertEqual(setup.current(),before)
            setup.commit(before,cfg)
            self.assertEqual(Settings.load().decision,cfg)
        self.assertEqual([p for p,_ in self.server.requests],
                         ["/v1/chat/completions"]*2+["/v1/systemone"]*2+["/v1/decide"]*2)
        self.assertNotIn("image_url",json.dumps(self.server.requests))
        setup.commit(setup.current(),None)
        self.assertFalse(self.path.exists())

    def test_changed_selection_and_failed_check_do_not_replace_config(self):
        before = setup.current()
        cfg = setup.candidate(self.url,"demo","decide")
        setup.commit(before,cfg)
        previous = self.path.read_bytes()
        with self.assertRaises(ValueError):
            setup.commit(before, None)
        self.server.stuck = True
        with self.assertRaises(ValueError):
            setup.check(cfg)
        self.assertEqual(previous, self.path.read_bytes())

    def test_published_service_never_becomes_a_static_binding(self):
        from skydive_pipeline import connection
        cfg = connection.PublishedDecision(protocol="decide",model="demo",url=self.url,timeout_s=2,
                                            auth_ref="none",capabilities=("choice","text"))
        with patch.object(connection,"discover",return_value=("ready",cfg)):
            setup.check(cfg)
            setup.commit(setup.current(),cfg)
            self.assertFalse(self.path.exists())
        with patch.object(connection,"discover",return_value=("off",None)):
            with self.assertRaises(connection.BindingChanged):
                setup.commit(setup.current(), cfg)
        self.assertFalse(self.path.exists())

    def test_remote_and_private_names_never_reach_the_network(self):
        for addr, model in (("https://example.org","demo"),("http://127.0.0.1:1234/?token=x","demo"),
                            (self.url,"secret:demo"), (self.url,"a:cloud")):
            with self.assertRaises(ValueError):
                setup.candidate(addr,model)
        self.assertEqual(self.server.requests,[])
        self.path.parent.mkdir()
        self.path.write_bytes(b"malformed")
        with self.assertRaises(ValueError):
            setup.current()
