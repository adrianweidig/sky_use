"""Multiple readers, one input owner. No desktop data, accounts or providers."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import skytools
import skyportable
from portable_stream import Feed, Window
from skydive_pipeline import session_access as permissions


class Contract(unittest.TestCase):
    def test_only_new_tools_are_announced(self):
        init=skytools.reply({"method":"initialize"})
        self.assertEqual(init["serverInfo"]["name"],"skyuse")
        tools={t["name"]:t for t in skytools.reply({"method":"tools/list"})["tools"]}
        self.assertIn("skyuse_windows", tools)
        self.assertIn("skyuse_memory", tools)
        self.assertTrue(all(k.startswith(("skyuse_","freefall_")) for k in tools))
        self.assertNotIn("skydive_",json.dumps(init))
        self.assertNotIn("skydivelocal",json.dumps(tools).lower())
        modes=tools["skyuse_start"]["inputSchema"]["properties"]["access"]["enum"]
        self.assertIn("observe",modes)
        self.assertIn(modes,[list(permissions.MODES),["observe"]])
        for rel in ("catalog/plugins/skyuse/.codex-plugin/plugin.json","catalog/plugins/skyuse/plugin.json",
                    "plugins/skyuse/.codex-plugin/plugin.json","plugins/skyuse/.claude-plugin/plugin.json"):
            metadata=json.loads((ROOT/rel).read_bytes())
            self.assertEqual(metadata["name"],"skyuse")
            self.assertEqual(metadata["version"],init["serverInfo"]["version"])
        for rel in ("catalog/plugins/skyuse/.mcp.json","plugins/skyuse/codex.mcp.json"):
            self.assertEqual(list(json.loads((ROOT/rel).read_bytes())["mcpServers"]),["skyuse"])
        self.assertIn("\nname: skyuse\n",(ROOT/"SKILL.md").read_text("utf8"))
        self.assertTrue((ROOT/"hermes/plugin.yaml").read_text("utf8").startswith("name: skyuse\n"))

    def test_old_connected_clients_keep_bounded_preview_semantics(self):
        with patch.object(skytools,"_invoke",return_value={"_preview_jpeg":"Zg=="}) as worker:
            for requested in (True,False):
                args={"session":"aa"*12}
                if requested:args.update(preview=True,region=[0,0,20,20])
                result=skytools.reply({"method":"tools/call","params":{"name":"skydive_observe","arguments":args}})
                self.assertEqual(len(result["content"]),2 if requested else 1)
                worker.assert_called_with("skyuse_observe",args,local=None)

    def test_rules_and_guidance(self):
        self.assertEqual(permissions.select("auto"),"auto")
        self.assertEqual(permissions.select("auto",activate=True),"control")
        self.assertEqual(permissions.select("auto",permissions=True),"control")
        self.assertEqual(permissions.select("auto",portal=True),"observe")
        for mode,kwargs in [("admin",{}),("observe",dict(activate=True)),("observe",dict(permissions=True)),
                            ("control",dict(portal=True))]:
            with self.assertRaises(ValueError):permissions.select(mode,**kwargs)
        for op in ("run","run_settled","run_task_click","run_guarded","run_feedback","run_route","run_simulation",
                   "control","pipeline","apps","focus","window","open","keyboard","send","unknown",None):
            with self.subTest(op=op),self.assertRaises(ValueError):
                permissions.require_access("observe",op)
        result=skytools.explain({"stream":{"window":"1.1","foreground":False,"access":"observe"}})
        self.assertNotIn("focus_step",result)
        self.assertEqual(result["input_state"],"read_only")
        self.assertEqual(skytools.explain({"error":permissions.BUSY})["code"],"control_busy")
        self.assertEqual(skytools.explain({"error":permissions.READ_ONLY})["code"],"read_only")

    def test_no_downgrade_on_permission_error(self):
        with patch("skyportable.lease",side_effect=PermissionError),skyportable.Desktop() as desktop:
            with self.assertRaises(PermissionError):
                desktop.acquire("auto")

    def test_registration_names(self):
        import yaml
        plugin=yaml.safe_load((ROOT/"hermes/plugin.yaml").read_bytes())
        self.assertEqual(plugin["name"],"skyuse")
        self.assertEqual(plugin["label"],"SkyUse")
        self.assertIn("skyuse_memory",plugin["provides_tools"])
        self.assertEqual(len(set(plugin["provides_tools"])),21)
        self.assertNotIn("skydive_",str(plugin))


class PortableTextAdvice(unittest.TestCase):
    """Portable dispatch with a memory feed and the real text-only Task policy."""
    facts = "The test panel counter showed 0042."
    step = "Keep observing."

    def setUp(self):
        d = self.desktop = self.enterContext(skyportable.Desktop())
        d.acquire("observe")
        d.token = "ab" * 12
        d.window = Window(2, 3, "Widget", "Panel 0041", (0, 0, 20, 20))
        d.generation = 4
        d.dll = Feed(d.generation, d.window.bounds[2:])
        d.dll.push(bytes(20 * 20 * 4))
        d.guard = Mock(cursor=None)
        d.driver = Mock(input=True, read_only=False)
        d.driver.name = "fixture"
        d.driver.current.return_value = Window(2, 3, "Widget", "Panel 0042", d.window.bounds)
        d.driver.foreground.return_value = 1
        endpoint = SimpleNamespace(model="fixture", protocol="systemone", remote=False)
        settings = SimpleNamespace(decision=endpoint, decision_mode="model", min_confidence=.65, min_margin=.15)
        d.task = skyportable.Task("Observe the neutral panel", settings)
        self.choice = self.enterContext(patch("skydive_pipeline.text_choice.choose",
                                               return_value=dict(choice_index=1, probabilities=[0, 1, 0, 0, 0])))

    def ask(self, **args):
        return self.desktop.invoke("skyuse_observe", dict(session=self.desktop.token, facts=self.facts,
                                                           assess=self.step, **args))

    def test_background_reader_receives_only_advice_and_current_model_count(self):
        d = self.desktop
        d.dll.push(bytes(20 * 20 * 4))
        with patch("skyportable.jpeg", side_effect=AssertionError("image")):
            result = self.ask(after_frame=1, timeout_ms=0)
        self.choice.assert_called_once()
        context = json.loads(self.choice.call_args.args[1])
        self.assertEqual((context["observed"], context["next_action"]), (self.facts, self.step))
        self.assertNotIn("Panel 0042", str(self.choice.call_args))
        stream, advice = result["stream"], result["assessment"]
        self.assertEqual((stream["window"], stream["generation"], stream["frames"]), ("2.3", 4, 2))
        self.assertEqual((stream["task"]["model_calls"], stream["task"]["actions"]), (1, 0))
        self.assertEqual((advice["model_input"], advice["advisory"], advice["state"]), ("text", True, "DONE"))
        self.assertEqual(stream["access"], "observe")
        self.assertTrue(stream["read_only"])
        self.assertFalse(stream["foreground"] or stream["input"] or stream["task"]["goal_reached"])
        self.assertFalse({"preview", "_preview_jpeg", "focus_step"} & result.keys())
        with self.assertRaisesRegex(ValueError, "Nur Lesen"):
            d.invoke("skyuse_run", dict(session=d.token, apply=True))
        d.driver.activate.assert_not_called()

    def test_background_does_not_enable_preview_image_assessment_or_remote_text(self):
        d = self.desktop
        for extra in (dict(assess=self.step), dict(preview=True, region=[0, 0, 10, 10]),
                      dict(facts=self.facts), dict(assess=self.step, facts=self.facts, preview=True),
                      dict(assess=self.step, facts=self.facts, verify_goal=True)):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                d.invoke("skyuse_observe", dict(session=d.token, **extra))
        d.task.settings.decision.remote = True
        with self.assertRaisesRegex(ValueError, "lokale Dienste"):
            self.ask()
        self.choice.assert_not_called()

    def test_controller_and_portal_still_require_the_active_target(self):
        d = self.desktop
        d.driver.read_only = True
        with self.assertRaises(ValueError):
            self.ask()
        d.driver.read_only = False
        d.access = "control"
        with self.assertRaises(ValueError):
            self.ask(access="observe")
        self.choice.assert_not_called()
        d.driver.foreground.return_value = 2
        def lose_focus(*args, **kwargs):
            d.driver.foreground.return_value = 1
            return self.choice.return_value
        self.choice.side_effect = lose_focus
        with self.assertRaises(ValueError):
            self.ask()
        self.choice.assert_called_once()
        d.driver.activate.assert_not_called()

    def test_reject_stale_target_before_call_and_discard_drift_during_advice(self):
        d = self.desktop
        other = Window(2, 4, "Widget", "Panel 0042", d.window.bounds)
        current = d.driver.current.return_value
        d.driver.current.return_value = other
        with self.assertRaises(ValueError):
            self.ask()
        d.driver.current.return_value = current
        self.choice.assert_not_called()
        for owner, field, replacement in ((d.driver.current, "return_value", other), (d, "generation", 5),
                                          (d, "token", None), (d, "access", "control"), (d, "task", None)):
            def change(*args, **kwargs):
                setattr(owner, field, replacement)
                return self.choice.return_value
            original = getattr(owner, field)
            self.choice.reset_mock()
            self.choice.side_effect = change
            with self.subTest(field=field):
                try:
                    with self.assertRaises(ValueError):
                        self.ask()
                    self.choice.assert_called_once()
                finally:
                    setattr(owner, field, original)

    def test_stop_while_waiting_for_inference_prevents_model_call(self):
        d = self.desktop
        d.task.inference = MagicMock()
        d.task.inference.__enter__.side_effect = lambda: d.dll.close("Esc")
        with self.assertRaisesRegex(RuntimeError, "Esc"):
            self.ask()
        self.choice.assert_not_called()

    def test_stop_during_assessment_discards_result(self):
        def stop(*args, **kwargs):
            self.desktop.dll.close("Esc")
            return self.choice.return_value
        self.choice.side_effect = stop
        with self.assertRaisesRegex(RuntimeError, "Esc"):
            self.ask()
        self.choice.assert_called_once()


@unittest.skipIf(sys.platform=="win32","POSIX flock; native Windows guard tested separately")
class ParallelDesktop(unittest.TestCase):
    def setUp(self):
        self.scratch=tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.enterContext(patch.object(Path,"home",return_value=Path(self.scratch.name)))
        self.drivers=[]
        self.enterContext(patch.object(skyportable,"backend",side_effect=self.backend))
        self.pool=skyportable.Sessions()
        self.addCleanup(self.pool.close)
    def backend(self):
        driver=Mock(input=True,read_only=False)
        driver.name="fixture"
        driver.windows.return_value=[Window(i,2,"Widget","Demo",(0,0,20,20)) for i in (1,2)]
        driver.states.return_value=((3,1),set(),False,False)
        driver.current.side_effect=lambda w:w
        driver.foreground.return_value=1
        def capture(w,feed):
            feed.push(bytes(20*20*4))
            sub=Mock()
            sub.close.side_effect=feed.close
            return sub
        driver.capture.side_effect=capture
        self.drivers.append(driver)
        return driver
    def start(self,mode,**opts):
        return self.pool.invoke("skyuse_start",dict(window="2.2",goal="Inspect a neutral panel",access=mode,**opts))
    def call(self,op,s,**args):
        return self.pool.invoke("skyuse_"+op,dict(session=s["session"],**args))

    def test_late_cleanup_of_a_stopped_stream_cannot_stop_a_new_controller(self):
        first = self.start("control")
        self.pool.sessions[first["session"]].dll.close("Esc")
        current = self.start("control")
        self.assertEqual(self.call("stop", first), dict(stopped=True, already_ended=True,
                                                         code="already_stopped", input_state="stopped"))
        with self.assertRaisesRegex(ValueError, "Unbekannte Sitzung"):
            self.call("stop", {"session": "never-issued"})
        with self.assertRaisesRegex(ValueError, "Unbekannte Sitzung"):
            self.call("status", first)
        self.assertEqual(self.call("status", current)["access"], "control")
        self.assertTrue(self.call("stop", current)["stopped"])
        self.assertTrue(self.call("stop", current)["already_ended"])

    def test_one_host_two_readers_one_controller_and_fresh_handoff(self):
        owner=self.start("control")
        reader=self.start("observe")
        other=self.start("auto")
        self.assertEqual(other["access"],"observe")
        self.assertEqual(len({x["session"] for x in (owner,reader,other)}),3)
        self.assertFalse(reader["stream"]["input"])
        for kind in ("control","auto"):
            with self.assertRaises(permissions.ControlBusy):self.start(kind,activate=True)
        for op in ("control","run","apps"):
            with self.assertRaisesRegex(ValueError,"Nur Lesen"):self.call(op,other,apply=True)
        self.assertEqual(self.call("status",owner)["access"],"control")
        self.call("stop",reader)
        self.assertEqual(self.call("status",other)["access"],"observe")
        self.call("stop",owner)
        self.assertFalse(self.call("status",other)["input"])
        with self.assertRaises(ValueError):self.call("run",other,apply=True)
        self.assertEqual(self.start("control")["access"],"control")
        self.assertEqual(len(self.pool.sessions),2)
        for d in self.drivers:
            d.activate.assert_not_called()
            d.key.assert_not_called()
            d.button.assert_not_called()

    def test_readers_survive_control_exit_and_inactive_tokens_are_not_reused(self):
        reader=self.start("observe")
        with skyportable.Desktop() as other:
            other.start("1.2","Observe a field",access="control")
            self.assertFalse(self.call("status",reader)["input"])
            with self.assertRaises(permissions.ControlBusy):self.start("control")
        self.assertTrue(self.start("auto")["stream"]["input"])
        self.call("stop",reader)
        with self.assertRaisesRegex(ValueError,"Unbekannte Sitzung"):self.call("status",reader)


@unittest.skipUnless(sys.platform=="win32","Windows session events")
class WindowsSessions(unittest.TestCase):
    def setUp(self):
        import sky
        self.sky=sky
        key="Local\\SkyUse.Test."+secrets.token_hex(10)
        self.enterContext(patch.object(sky,"STOP",key+".c"))
        self.enterContext(patch.object(sky,"OBSERVERS_STOP",key+".r"))
        self.enterContext(patch.object(sky,"native",return_value={}))
        self.enterContext(patch.object(sky.ownership,"reserve",return_value=None))

    def start(self,mode):
        worker=self.sky.Session()
        self.addCleanup(worker.close)
        worker.acquire(mode)
        return worker

    def test_updater_sees_readers_and_control_without_importing_the_capture_engine(self):
        import skyuse_managed_update as updates
        self.enterContext(patch.object(permissions,"CONTROL_EVENT",self.sky.STOP))
        self.enterContext(patch.object(permissions,"OBSERVERS_EVENT",self.sky.OBSERVERS_STOP))
        with patch.dict(sys.modules,{"sky":None,"engine":None}):
            self.assertFalse(updates.desktop_busy())
            for mode in ("observe","control"):
                with self.subTest(mode=mode):
                    worker=self.start(mode)
                    self.assertTrue(updates.desktop_busy())
                    worker.close()
                    self.assertFalse(updates.desktop_busy())

    def test_isolated_kernel_events_and_rejection_before_dispatch(self):
        s=self.sky
        self.assertFalse(any(s.desktop_access().values()))
        first=self.start("observe")
        owner=self.start("control")
        second=self.start("auto")
        self.assertTrue(all(s.desktop_access().values()))
        with self.assertRaises(permissions.ControlBusy):self.start("control")
        with patch.object(s,"request",return_value={}) as sink:
            for op in ("run","control","apps","pipeline","run_task_click","run_settled","run_guarded","run_feedback"):
                with self.assertRaisesRegex(ValueError,"Nur Lesen"):second.dispatch(dict(op=op))
            sink.assert_not_called()
            self.assertEqual(second.dispatch(dict(op="stats"))["access"],"observe")
        first.close()
        self.assertTrue(all(s.desktop_access().values()))
        owner.close()
        self.assertEqual(s.desktop_access(),{"controller_active":False,"readers_active":True})
        self.assertEqual(second.access,"observe")
        new=self.start("control")
        self.assertTrue(s.stop()["stop_requested"])
        for worker in (new,second):self.assertEqual(s.K.WaitForSingleObject(worker.event,0),0)

    def test_conflict_with_other_input_path_releases_control_before_observing(self):
        with patch.object(self.sky.ownership,"reserve",side_effect=permissions.ControlBusy):
            reader=self.start("auto")
            self.assertEqual(reader.access,"observe")
            self.assertFalse(self.sky.desktop_access()["controller_active"])
        self.assertEqual(self.start("control").access,"control")


if __name__=="__main__":
    unittest.main()
