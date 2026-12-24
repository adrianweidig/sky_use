"""Security and regression fixtures. Never show a permission dialog or use the real desktop."""
import json
from pathlib import Path
import sys
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import test_adapters
from test_adapters import SESSION, START
from skydive_pipeline import simulation as sim
from skydive_pipeline.anchors import Anchors
from portable_stream import Frame
from portable_targets import Lookup
import skyportable

RULE = dict(target="Purchase",context="200 test points",limit=2)
ROI = [12,16,425,200]
ROWS = [dict(label=RULE["target"],role="text",box=[50,34,90,25]),
        dict(label=RULE["context"],role="text",box=[60,124,165,27])]


def state():
    return dict(window=START["window"],bounds=[0,0,640,480],generation=1,frames=4,foreground=True)


def owner():
    return "training-fixture","Local simulation"


def click(anchor):
    return dict(action="click",via="ocr",target=RULE["target"],anchor=anchor)


def request(anchor):
    return dict(session=SESSION,apply=True,simulation_click=True,plan=[click(anchor)])


class Rules(unittest.TestCase):
    def test_explicit_consent_is_local_and_never_accepted_from_arguments(self):
        for response in (False,None,"yes",1):
            with patch.object(sim,"local_confirmation",return_value=response),self.assertRaises(ValueError):
                sim.request([RULE],state,owner)
        with patch.object(sim,"local_confirmation") as ask:
            for rules in (None,[],[RULE,RULE], [dict(RULE,approved=True)], [dict(RULE,limit=True)],
                          [dict(RULE,limit=21)], [dict(RULE,target="PowerShell")],
                          [dict(RULE,target="Purchase subscription")],[dict(RULE,context="Visa 200")],
                          [dict(RULE,context="200 EUR")],[dict(RULE,context="Test\ninjection")],
                          [dict(RULE,context="*")],[dict(RULE,context="Checkout now")],
                          [dict(RULE,target="Post remove")],[dict(RULE,context="200\u202e test points")]):
                with self.subTest(rules=rules),self.assertRaises(ValueError):
                    sim.request(rules,state,owner)
            for name in ("chrome.exe","powershell.exe","mail","firefox","WhatsApp.Root.exe","Slack","safari","steam.exe",""):
                with self.subTest(name=name),self.assertRaises(ValueError):
                    sim.request([RULE],state,lambda:(name,"Test"))
            ask.assert_not_called()

    def test_default_deny_timeout_or_bad_process_response(self):
        for code,raw,ok in ((0,b"approved",True),(0,b"YES",False),(1,b"approved",False),(0,b"",False)):
            with patch.object(sim.subprocess,"run",return_value=SimpleNamespace(returncode=code,stdout=raw)) as sp:
                self.assertIs(sim.local_confirmation("test","11.33",[RULE]),ok)
                self.assertNotIn("Purchase",str(sp.call_args.args))
        with patch.object(sim.subprocess,"run",side_effect=OSError):
            self.assertFalse(sim.local_confirmation("test","1.2",[RULE]))

    def test_deny_switch_or_timeout_before_consumption(self):
        for issue in ("window","title","app","generation","foreground","bounds","timeout","inspection_age"):
            data = state()
            current = list(owner())
            with patch.object(sim,"local_confirmation",return_value=True):
                scope = sim.request([RULE],lambda:data,lambda:tuple(current))
            anchors=Anchors()
            item = anchors.issue(data,ROWS,"ocr",ROI)[0]
            args=request(item["anchor"])
            ticket=scope.prepare(args,anchors)
            ticket.verify(dict(ticket.step,region=ROI),ROWS)
            if issue=="timeout":scope.expires=0
            elif issue=="inspection_age":ticket.started-=3
            elif issue=="app":current[0]="Other application"
            elif issue=="title":current[1]="Other window"
            else:data[issue]={"window":"88.99","generation":2,"foreground":False,"bounds":[1,0,640,480]}[issue]
            with self.subTest(issue=issue),self.assertRaises(ValueError):ticket.spend(ticket.step)
            if issue!="inspection_age":self.assertFalse(scope.status()["active"])

    def test_no_extension_to_keyboard_more_clicks_preview_or_different_sources(self):
        args = request("a"*16)
        step = args["plan"][0]
        for extra in (dict(apply=False),dict(approved=True),dict(preview_region=ROI),dict(simulation_click=1),
                      dict(plan=[step,step]),dict(plan=[dict(step,action="double")]),
                      dict(plan=[dict(step,via="preview")]),dict(plan=[dict(step,region=ROI)]),
                      dict(plan=[dict(action="key",key="enter")])):
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                sim.validate_request(dict(args,**extra))
        with patch.object(sim,"local_confirmation",return_value=True):
            scope=sim.request([RULE],state,owner)
        anchors=Anchors()
        for source,roi in (("ocr",None),("ocr",[0,0,640,480]),("uia",ROI),("ocr",[400,50,300,150])):
            anchor=anchors.issue(state(),ROWS,source,roi)[0]["anchor"]
            with self.assertRaises(ValueError):scope.prepare(request(anchor),anchors)


class SimulationAdapters(unittest.TestCase):
    def setUp(self):
        a = self.fixture = test_adapters.Adapters()
        self.addCleanup(a.doCleanups)
        a.setUp()
        self.d=a.desktop
        a.codex("start",**START)
        self.rows=ROWS
        self.d.engine.native = self.native
        self.task=self.d.engine.task
        self.approve=self.enterContext(patch.object(sim,"local_confirmation",return_value=True))

    def native(self, cmd, **kw):
        raw = self.d.native(cmd,**kw)
        if cmd=="ocr":raw.update(targets=self.rows)
        return raw

    def grant(self):
        self.task.simulation=sim.request([RULE],lambda:self.native("stats"),owner)

    def anchor(self):
        data=self.fixture.codex("inspect",session=SESSION,region=ROI,ocr=True,match=RULE["target"])
        return data["targets"][0]["anchor"]

    def test_both_clients_share_a_limited_lease_with_fresh_ocr(self):
        self.grant()
        for i,caller in enumerate((self.fixture.codex,self.fixture.hermes)):
            args=request(self.anchor())
            normal=caller("run",**dict(args,simulation_click=False))
            self.assertEqual(normal["code"],"confirmation_required")
            data=caller("run",**args)
            self.assertNotIn("error",data)
            self.assertTrue(data["steps"][0]["simulation_click"])
            self.assertNotIn(RULE["context"],json.dumps(data))
            self.assertEqual(data["stream"]["simulation"]["remaining"],1-i)
            self.assertIn("error",caller("run",**args))
            self.assertEqual(len(self.d.input),i+1)
        self.assertIn("error",self.fixture.codex("run",**request(self.anchor())))
        self.assertEqual(len(self.d.input),2)
        self.approve.assert_called_once()

    def test_no_lease_and_no_relabeling(self):
        args=request(self.anchor())
        self.assertIn("error",self.fixture.codex("run",**args))
        self.approve.assert_not_called()
        self.grant()
        for label in ("Post","Delete","PowerShell","Purchase private","Other"):
            args["plan"][0]["target"]=label
            self.assertIn("error",self.fixture.hermes("run",**args))
        self.assertFalse(self.d.input)

    def test_bad_scene_duplicate_currency_changed_button_never_sent(self):
        self.grant()
        args=request(self.anchor())
        for rows in ([ROWS[0]],ROWS+[dict(ROWS[1],box=[60,159,165,27])],
                     [ROWS[0],dict(ROWS[1],label="900 test points")],
                     [ROWS[0],dict(ROWS[1],confidence=51)],
                     [ROWS[0],dict(ROWS[1],box=ROWS[0]["box"])],
                     [dict(ROWS[0],box=[60,34,90,25]),ROWS[1]],
                     ROWS+[dict(label="USD 24",box=[60,167,140,20],role="text")]):
            self.rows=rows
            self.assertIn("error",self.fixture.codex("run",**args))
        self.rows=ROWS
        self.d.change=.001
        self.assertIn("error",self.fixture.codex("run",**args))
        self.assertFalse(self.d.input)
        self.assertEqual(self.task.simulation.status()["remaining"],2)

    def test_native_dispatch_failure_consumes_before_send_and_forbids_replay(self):
        self.grant()
        args=request(self.anchor())
        def fail(cmd,**kw):
            if cmd=="send":raise RuntimeError("Result unknown")
            return self.native(cmd,**kw)
        with patch.object(self.d.engine,"native",side_effect=fail):
            self.assertEqual(self.fixture.codex("run",**args)["error"],"Result unknown")
        self.assertEqual(self.task.simulation.status()["remaining"],1)
        self.assertIn("error",self.fixture.codex("run",**args))
        self.assertFalse(self.d.input)


class PortableSimulation(unittest.TestCase):
    def test_click_needs_stable_context_pixels(self):
        for changed in (True,False):
            anchors = Anchors()
            with patch.object(sim,"local_confirmation",return_value=True):
                scope = sim.request([RULE],state,owner)
            task=SimpleNamespace(anchors=anchors,simulation=scope,progress=Mock())
            anchor=anchors.issue(state(),ROWS,"ocr",ROI)[0]["anchor"]
            args=request(anchor)
            window=SimpleNamespace(token=START["window"])
            feed=Mock()
            base=Frame(4,0.,(640,480),bytes(640*480*4))
            pixels=bytearray(base.pixels)
            if changed:pixels[(128*640+75)*4]=255
            feed.read.return_value=Frame(5,0.,base.size,bytes(pixels))
            lookup=Lookup(Mock(),window,feed,task)
            lookup.scan=Mock(return_value=(ROWS,base))
            app=SimpleNamespace(window=window,guard=Mock(),task=task,check=lambda:None,live=Mock(),
                                stats=state,dll=feed,lookup=lookup)
            app.guard.arm.side_effect=nullcontext
            result = skyportable.Desktop.run(app,args["plan"],True,permit=sim.ticket(task,args))
            self.assertEqual("error" in result,changed)
            self.assertEqual(app.guard.mouse.call_count,int(not changed))
            self.assertEqual(scope.status()["remaining"],2 if changed else 1)
