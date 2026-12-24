"""Client-to-engine permission and route tests with a simulated OS boundary."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import test_adapters
from test_adapters import SESSION, WINDOW
from skydive_pipeline import simulation as sim
from skydive_pipeline.anchors import Anchors
from test_simulation import state, owner, request, ROWS, RULE, ROI


GRANT=dict(scope="local_simulation",app="example.exe",effects=["pay","send","delete"])
EXACT=dict(scope="exact_actions",app="example.exe",
           actions=[dict(target="Remove",context="Test record")])
START=dict(window=WINDOW,goal="Complete the selected exercise",activate=True,success_label="Finished")
TARGET=dict(action="click",via="ocr",target="Purchase",context="200 test points")


def route(*choices):
    return dict(session=SESSION,apply=True,goal_region=ROI,route_by_label=True,
                plan=[dict(action="click",target=c) if isinstance(c,str) else c for c in choices])


def rows(labels):
    return [dict(label=s,role="text",box=[50,34+32*i,145,25]) for i,s in enumerate(labels)]


class Grants(unittest.TestCase):
    def test_scoped_host_mandate_does_not_expire_after_30_min_or_accumulate_anchors(self):
        for local in (True,False):
            grant=None if local else dict(GRANT,app=owner()[0])
            grants=[dict(target=RULE["target"],context=RULE["context"])] if local else None
            with patch.object(sim,"local_confirmation",return_value=True) as dialog,patch.object(sim,"clock") as t:
                t.return_value=0
                scope=sim.request(grants,state,owner,grant=grant)
                self.assertEqual(dialog.call_count,int(local))
                anchors=Anchors()
                for n in range(160):
                    t.return_value=n*90
                    step=anchors.issue(state(),ROWS[:1],"ocr",ROI)[0]
                    req=request(step["anchor"])
                    if not local:
                        del req["simulation_click"]
                        req.update(task_click=True,context=RULE["context"])
                    ticket=scope.prepare(req,anchors)
                    replay=scope.prepare(req,anchors)
                    for item in (ticket,replay):item.verify(dict(item.step,region=ROI),ROWS)
                    ticket.spend(ticket.step)
                    with self.assertRaises(ValueError):replay.spend(replay.step)
                    self.assertFalse(anchors.items)
                self.assertTrue(scope.status()["active"])
                self.assertIsNone(scope.status()["remaining"])
                self.assertEqual(scope.status()["consumed"],160)

    def test_legacy_dialog_can_honor_larger_explicit_limit(self):
        with patch.object(sim,"local_confirmation",return_value=True):
            self.assertEqual(sim.request([dict(RULE,limit=250)],state,owner).status()["remaining"],250)

    def test_no_invented_permissions_or_real_payments(self):
        for bad in (dict(GRANT,approved=True),dict(GRANT,effects=[]),dict(GRANT,scope="global"),
                    dict(GRANT,app="*"),dict(GRANT,limit=True),dict(GRANT,limit=0),
                    dict(GRANT,effects=["send","send"]),dict(GRANT,effects=["system"]),
                    dict(GRANT,actions=[]),dict(EXACT,actions=[RULE]),dict(EXACT,actions=[]),
                    dict(EXACT,actions=[dict(target="Remove",context="*")])):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                sim.validate_start(grant=bad)
        with self.assertRaises(ValueError):sim.validate_start([RULE],GRANT)
        for app in ("different.exe","chrome.exe","firefox","WhatsApp.Root.exe","powershell.exe"):
            grant=GRANT if app=="different.exe" else dict(GRANT,app=app)
            with self.assertRaises(ValueError):sim.request(None,state,lambda:(app,"Local"),grant=grant)


class Clients(unittest.TestCase):
    def setUp(self):
        self.f=test_adapters.Adapters()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.d=self.f.desktop
        self.d.engine.native=self.native
        self.frame=3
        self.screens=[["Begin"],["Confirm"],["Finished"]]
        self.scans=0
        self.on_scan=None
        self.dialog=self.enterContext(patch.object(sim,"local_confirmation",
                                                  side_effect=AssertionError("Unexpected dialog")))

    def native(self,cmd,**kw):
        raw=self.d.native(cmd,**kw)
        if cmd=="stats":raw.update(frames=self.frame)
        if cmd=="send":self.frame+=1
        if cmd=="ocr":
            self.scans+=1
            if self.on_scan:self.on_scan(self.scans)
            visible=self.screens[min(len(self.d.input),len(self.screens)-1)]
            raw.update(targets=rows(visible),frame=self.frame)
        return raw

    def start(self,grant=None):
        opts={} if grant is None else dict(task_permissions=grant)
        data=self.f.codex("start",**START,**opts)
        self.assertNotIn("error",data)
        return data

    def test_route_chooses_by_screen_not_position_and_stops_before_further_input(self):
        self.start()
        data=self.f.hermes("run",**route("Confirm","Skip","Begin"))
        self.assertTrue(data["goal_reached"],data)
        self.assertEqual([x["route_choice"] for x in data["steps"]],[3,1])
        self.assertEqual(data["verification"]["frame"],5)
        self.assertEqual(len(self.d.input),2)
        self.assertTrue(self.f.codex("status",session=SESSION)["task"]["goal_reached"])
        self.assertIn("error",self.f.codex("run",**route("Begin")))
        self.assertEqual(len(self.d.input),2)

    def test_already_visible_is_zero_input_and_closes_permission(self):
        self.start(GRANT)
        self.screens=[["Begin","Finished"]]
        data=self.f.codex("run",**route("Begin"))
        self.assertTrue(data["goal_reached"])
        self.assertFalse(data["stream"]["task_permissions"]["active"])
        self.assertEqual(data["steps"],[])
        self.assertFalse(self.d.input)

    def test_adaptive_path_crosses_more_than_twenty_scoped_screens(self):
        self.start(GRANT)
        names=[f"Purchase unit {i}" for i in range(25)]
        self.screens=[[n,TARGET["context"]] for n in reversed(names)]+[["Finished"]]
        data=self.f.hermes("run",**route(*(dict(TARGET,target=name) for name in names)))
        self.assertTrue(data["goal_reached"],data)
        self.assertEqual(data["stream"]["task_permissions"]["consumed"],25)
        self.assertEqual(data["stream"]["task"]["actions"],25)
        self.assertTrue(all(step["task_click"] for step in data["steps"]))
        self.assertNotIn(TARGET["context"],json.dumps(data))
        self.assertNotIn("Purchase",json.dumps(data))
        self.assertEqual(len(self.d.input),25)

    def test_wrong_app_or_simultaneous_grants_fail_at_start(self):
        args=dict(START,task_permissions=GRANT,simulation_rules=[RULE])
        self.assertIn("error",self.f.hermes("start",**args))
        self.assertIsNone(self.d.token)
        self.assertIn("error",self.f.codex("start",**dict(START,task_permissions=dict(GRANT,app="wrong.exe"))))
        self.assertFalse(self.d.input)

    def test_every_option_must_be_authorized_before_first_input(self):
        self.start(dict(GRANT,effects=["send"]))
        for bad in ("Purchase", TARGET, dict(TARGET,context="200 USD"),dict(TARGET,target="PowerShell"),
                    dict(action="key",key="enter"),dict(action="click",target="Begin"),
                    dict(action="click",target="Finished"),dict(action="click",target="Other",point=[1,1])):
            self.assertIn("error",self.f.codex("run",**route("Begin",bad)),bad)
        self.assertFalse(self.d.input)
        self.assertEqual(self.scans,0)

    def test_ambiguous_path_and_changed_scene_fail_closed(self):
        self.start()
        self.screens=[["Begin","Confirm"]]
        self.assertEqual(self.f.codex("run",**route("Begin","Confirm"))["code"],"route_ambiguous")
        self.screens=[["Begin"]]
        def changed(n):
            if n==3:self.screens=[["Begin","Finished"]]
        self.on_scan=changed
        self.assertEqual(self.f.hermes("run",**route("Begin"))["code"],"route_changed")
        self.assertFalse(self.d.input)

    def test_stop_retains_receipt_and_never_retries(self):
        self.start()
        def stopped(n):
            if n==3:self.d.interrupted=True
        self.on_scan=stopped
        data=self.f.hermes("run",**route("Confirm","Begin"))
        self.assertEqual(data["code"],"manual_stop",data)
        self.assertTrue(data["requires_user_resume"])
        self.assertEqual(len(data["steps"]),1)
        self.assertEqual(len(self.d.input),1)

    def test_stalled_frame_or_cycle_never_replays_previous_input(self):
        self.start()
        self.screens=[["Begin"],["Confirm"],["Begin"]]
        data=self.f.hermes("run",**route("Confirm","Begin"))
        self.assertEqual(data["code"],"route_cycle",data)
        self.assertEqual(len(self.d.input),2)
        self.screens=[["Begin"]]
        with patch("skydive_pipeline.goal_route.clock",side_effect=[0,.1,.2,.3,.4,2.1]):
            data=self.f.codex("run",**route("Begin"))
        self.assertEqual(data["code"],"route_no_progress",data)
        self.assertEqual(len(self.d.input),3)

    def test_exact_actions_require_same_context_and_default_to_one(self):
        self.start(EXACT)
        self.screens=[["Remove","Test record"]]
        def args(context):
            item=self.f.codex("inspect",session=SESSION,region=ROI,ocr=True,match="Remove")["targets"][0]
            return dict(session=SESSION,apply=True,task_click=True,context=context,
                        plan=[dict(action="click",via="ocr",target="Remove",anchor=item["anchor"])])
        self.assertIn("error",self.f.codex("run",**args("Other record")))
        req=args("Test record")
        self.assertIn("error",self.f.hermes("run",**dict(req,task_permissions=GRANT)))
        data=self.f.hermes("run",**req)
        self.assertNotIn("error",data)
        self.assertFalse(data["stream"]["task_permissions"]["active"])
        self.assertNotIn("Test record",json.dumps(data))
        self.assertIn("error",self.f.codex("run",**args("Test record")))
        self.assertEqual(len(self.d.input),1)

    def test_explicit_limit_survives_multiple_batches(self):
        self.start(dict(GRANT,limit=2))
        self.screens=[["Purchase","200 test points"]]
        for n in range(3):
            item=self.f.hermes("inspect",session=SESSION,region=ROI,ocr=True)["targets"][0]
            args=dict(session=SESSION,apply=True,task_click=True,context=TARGET["context"],
                      plan=[dict(action="click",via="ocr",target="Purchase",anchor=item["anchor"])])
            data=self.f.codex("run",**args)
            self.assertEqual("error" in data,n==2)
        self.assertEqual(len(self.d.input),2)


if __name__=="__main__":
    unittest.main()
