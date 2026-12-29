"""SkyUse adapter integration. Real JSON-RPC, Hermes registration and action logic.

Only the Windows and model boundaries are simulated. No live desktop, profiles,
model service, network or worker processes are needed.
"""
import ctypes
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
WINDOW, OTHER = "110.22", "120.23"
SESSION = "ac" * 12
START = dict(window=WINDOW, goal="Öffne die Übersicht", success_label="Übersicht",
             parallel=16, stagger_ms=10, latency_target_ms=670,
             activate=True, model_watch="Ist die Übersicht geöffnet?", model_region=[0, 0, 240, 120])
CLICK = dict(action="click", target="Öffnen", via="uia")
CONTROL = dict(region=[10, 20, 200, 100], goal_region=[20, 20, 80, 40],
               parallel=8, stagger_ms=30, latency_target_ms=750,
               allowed=["left", "right"], options=[
                   dict(keys=["left"], description="Marke nach links verschieben"),
                   dict(keys=["right"], description="Marke nach rechts verschieben")],
               tracking=dict(axis="horizontal", origin=[430, 250], negative="left",
                             positive="right", contrast=38))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DesktopBoundary:
    """Replace physical effects, but keep the production checks and task context."""

    def __init__(self, engine):
        self.engine = engine
        self.window, self.foreground = WINDOW, True
        self.token = None
        self.calls, self.input = [], []
        self.labels = ["Öffnen"]
        self.label_gap = 0
        self.change = 0.
        self.interrupt_hold = self.interrupted = False
        engine.native = self.native
        engine.dll.sky_watch.side_effect = lambda _: self.interrupted
        engine.U.GetWindowThreadProcessId.side_effect = self.owner
        engine.K.QueryFullProcessImageNameW.side_effect = self.name
        engine.live = SimpleNamespace(report=lambda: {"state": "live", "processed": 3},
                                      wait=lambda *a, **kw: {"frame": 3, "change": .15})

    @staticmethod
    def owner(hwnd, value):
        value._obj.value = {110: 22, 120: 23}[hwnd]

    @staticmethod
    def name(handle, flags, path, size):
        path.value = "example.exe"
        return True

    def start(self, **args):
        from skydive_pipeline.task import Task
        from skydive_pipeline.config import Settings
        self.start_args = args
        self.engine.task = Task(args["goal"], Settings(decision=dict(protocol="systemone",url="http://127.0.0.1:1",model="test-choice")), args.get("success_label"))
        if "task_permissions" in args:
            from skydive_pipeline.simulation import request
            self.engine.task.simulation=request(None,lambda:self.engine.native("stats"),
                lambda:("example.exe","Training workspace"),grant=args["task_permissions"])
        self.token = SESSION
        return dict(session=self.token, stream=self.engine.describe())

    def client(self, token, request):
        if not self.token or token != self.token:
            raise ValueError("Sitzung beendet")
        if request["op"] == "stop":
            self.token = None
            return {"stopped": True}
        if self.interrupted:
            raise PermissionError("Test stop")
        return self.engine.request(request)

    def native(self, cmd, **args):
        self.calls.append(cmd)
        if cmd == "stats":
            return dict(window=self.window, foreground=self.foreground, generation=1,
                        frames=3, bounds=[0, 0, 640, 480])
        if cmd in ("pin", "wait"):
            return {"frame": 3}
        if cmd == "vision":
            return {"frame": 3, "jpeg": "AA=="}
        if cmd in ("controls", "ocr"):
            return {"frame": 3, "targets": [
                {"label": s, "role": "button", "box": [40+i*self.label_gap, 30, 60, 20]}
                for i,s in enumerate(self.labels)]}
        if cmd == "compare":
            return dict(frame=3, change=self.change, contrast=80)
        if cmd == "switch":
            self.window = f"{args['hwnd']}.{args['pid']}"
            self.foreground = args["activate"]
            return dict(window=self.window, activation="ok")
        if cmd in ("send", "keyboard", "chord"):
            self.input.append((cmd, args))
            if cmd == "chord" and self.interrupt_hold:
                self.interrupted = True
        elif cmd not in ("arm", "disarm", "forget"):
            raise AssertionError(f"Unexpected native call {cmd}")
        return {}


class Adapters(unittest.TestCase):
    def setUp(self):
        # Use the repository checkout even if the installed adapters are older.
        self.enterContext(patch.object(sys, "path", [str(SCRIPTS), *sys.path]))
        with patch.object(ctypes, "WinDLL", create=True, side_effect=lambda *a, **kw: Mock()):
            engine = load("engine", SCRIPTS / "engine.py")
        self.desktop = DesktopBoundary(engine)
        # The window IDs belong to DesktopBoundary, never to the host desktop.
        self.modal = self.enterContext(patch.object(engine.owned_dialog, "modal", return_value=None))
        self.enterContext(patch.dict(sys.modules, engine=engine, sky=self.desktop))
        self.mcp = load("skytools", SCRIPTS / "skytools.py")
        spec = importlib.util.spec_from_file_location("hermes_adapter", ROOT / "hermes" / "__init__.py")
        hermes = importlib.util.module_from_spec(spec)
        contracts = importlib.util.spec_from_file_location("skyuse_contracts", SCRIPTS / "skytools.py")
        with patch.dict(os.environ, LOCALAPPDATA=str(ROOT)), patch("atexit.register"), \
                patch.object(importlib.util, "spec_from_file_location", return_value=contracts):
            spec.loader.exec_module(hermes)
        self.registry = {}
        ctx = Mock()
        ctx.register_tool.side_effect = lambda **t: self.registry.update({t["name"]: t})
        hermes.register(ctx)
        self.register_section = ctx.register_system_prompt_section
        # Drive the actual Hermes byte transport against the actual MCP handler.
        # Only the OS process and idle timer are replaced.
        self.worker = Mock()
        self.worker.poll.return_value = None
        self.worker.stdin.write.side_effect = self.respond
        hermes.threading = SimpleNamespace(Timer=Mock())
        hermes.subprocess = SimpleNamespace(Popen=Mock(side_effect=AssertionError("Unexpected spawn")))
        hermes.bridge = SimpleNamespace(lock=threading.RLock(), server=self.worker, counter=0, timer=None)

    def rpc(self, msg):
        reader = io.BytesIO(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
        writer = io.BytesIO()
        with patch.object(sys, "stdin", SimpleNamespace(buffer=reader)), \
                patch.object(sys, "stdout", SimpleNamespace(buffer=writer)), \
                patch.object(sys, "path", list(sys.path)):
            self.mcp.serve_stdio()
        return json.loads(writer.getvalue())

    def respond(self, raw):
        self.worker.stdout.readline.return_value = json.dumps(self.rpc(json.loads(raw))).encode() + b"\n"

    def codex(self, tool, **args):
        msg = dict(jsonrpc="2.0", id=17, method="tools/call",
                   params=dict(name="skyuse_" + tool, arguments=args))
        reply = self.rpc(msg)
        self.assertEqual(reply["id"], 17)
        body = reply["result"]
        data = json.loads(body["content"][0]["text"])
        self.assertEqual(body["isError"], "error" in data)
        return data

    def hermes(self, tool, **args):
        return json.loads(self.registry["skyuse_" + tool]["handler"](args))

    def test_hermes_accepts_the_complete_registered_guide(self):
        # Hermes drops an entire section over max_chars, even when tools load.
        self.register_section.assert_called_once()
        name, guide = self.register_section.call_args.args
        self.assertEqual(name, "skyuse")
        self.assertLessEqual(len(guide), 4000)
        for cue in ("skyuse_windows", "skyuse_start", "access=observe", "task_permissions",
                    "suggestion.index", "Esc", "skyuse_stop"):
            self.assertIn(cue, guide)

    def test_native_only_wait_repaint_and_check_goal_without_model(self):
        controller = self.desktop.engine
        controller.live = None
        token = self.codex("start", window=WINDOW, goal=START["goal"], success_label="Ready",
                           native_only=True)["session"]
        initial = self.hermes("observe", session=token, after_frame=3, timeout_ms=0)
        self.assertTrue(initial["timed_out"])
        self.assertIsNone(initial["event"])
        original = self.desktop.native
        current = 3

        def capture(cmd, **args):
            nonlocal current
            if cmd == "wait":
                self.assertEqual(args["after"], current)
                self.assertTrue(1 <= args["ms"] <= 50)
                current += 1
                self.desktop.labels = ["Ready"]
                cmd = "stats"
            data = original(cmd, **args)
            if cmd == "stats":
                data["frames"] = current
            if cmd == "ocr":
                data["frame"] = current
            return data

        controller.native = capture
        result = self.codex("observe", session=token, verify_goal=True, region=[20,10,160,80])
        self.assertEqual(result["event"], {"frame": 3, "source": "native"})
        self.assertTrue(result["verification"]["matched"])
        self.assertEqual(result["verification"]["frame"], 4)
        self.assertEqual(result["stream"]["frames"], 4)
        self.assertEqual(result["stream"]["vision_stream"]["state"], "native_only")
        self.assertTrue(self.hermes("status", session=token)["task"]["goal_reached"])
        self.assertNotIn("vision", self.desktop.calls)
        self.assertEqual(self.desktop.input, [])

    def test_native_only_refuses_motion_and_changed_stream_before_input(self):
        controller = self.desktop.engine
        controller.live = None
        token = self.codex("start", window=WINDOW, goal=START["goal"], native_only=True)["session"]
        result = self.hermes("run", session=token, plan=[CLICK, dict(action="wait_change")], apply=True)
        self.assertIn("Live-Encoder", result["error"])
        self.assertEqual(self.desktop.input, [])
        self.assertIn("after_frame", self.codex("observe", session=token, threshold=.05)["error"])
        stats = self.desktop.native("stats")
        controller.native = Mock(return_value={**stats,"window":OTHER,"frames":4})
        with self.assertRaisesRegex(ValueError, "gewechselt"):
            controller._native_event(stats,3,.1)
        self.desktop.interrupted = True
        with self.assertRaisesRegex(ValueError, "Stopp"):
            controller._native_event(stats,0,.1)

    def test_registered_tools_have_matching_parameters_and_platforms(self):
        result = self.rpc(dict(jsonrpc="2.0", id=1, method="tools/list"))["result"]
        by_name = {t["name"]: t for t in result["tools"]}
        self.assertEqual(len(result["tools"]), len(by_name))
        self.assertEqual(set(by_name), set(self.registry))
        for name, tool in by_name.items():
            entry = self.registry[name]
            self.assertEqual(tool["inputSchema"], entry["schema"]["parameters"])
            self.assertEqual(tool["description"], entry["description"])
            self.assertIn("desktop", entry["default_platforms"])
            self.assertTrue(callable(entry["handler"]))
        self.assertTrue({"window", "goal"} <= set(by_name["skyuse_start"]["inputSchema"]["required"]))
        control = by_name["skyuse_control"]["inputSchema"]
        self.assertEqual(set(control["required"]), {"session", "region", "allowed", "options", "apply"})
        fields = control["properties"]
        start=by_name["skyuse_start"]["inputSchema"]["properties"]
        for item in ("parallel","latency_target_ms","stagger_ms"):
            self.assertEqual(start[item],fields[item])
        self.assertEqual(fields["anticipate"]["type"],"boolean")
        self.assertEqual(fields["apply"]["type"], "boolean")
        for field, low, high in (("parallel", 1, 16), ("stagger_ms", 0, 3000), ("latency_target_ms", 50, 3000)):
            self.assertEqual(fields[field]["type"], "integer")
            self.assertEqual((fields[field]["minimum"], fields[field]["maximum"]), (low, high))
        self.assertEqual(fields["tracking"]["type"], "object")
        self.assertEqual(set(fields["tracking"]["required"]), {"axis", "origin", "negative", "positive"})
        self.assertFalse(fields["tracking"]["additionalProperties"])
        option = fields["options"]["items"]
        self.assertEqual(set(option["required"]), {"description", "keys"})
        self.assertEqual(option["properties"]["keys"], fields["allowed"])
        self.assertFalse(self.desktop.calls)

    def control_boundary(self):
        # A blank frame and no decision. Run the real dispatch, policy, servo and stop check.
        # Resolve the current module after each test's sys.modules isolation.
        control = importlib.import_module("skydive_pipeline.control")
        engine = self.desktop.engine
        engine.U.GetForegroundWindow.return_value = 110
        engine.U.GetWindowTextW.side_effect = lambda _, buf, size: setattr(buf, "value", "Übersicht")
        engine.dll.sky_region_scaled.return_value = 1
        native = self.enterContext(patch("skydive_pipeline.native.Native"))
        native.return_value.context.return_value = {"app": "example.exe"}
        features = self.enterContext(patch("skydive_pipeline.motion.library"))
        features.return_value.features.return_value = 0
        decisions = self.enterContext(patch.object(control, "Decisions"))
        decisions.return_value.configure_mock(result=None, error=None, stopped=False)
        decisions.return_value.report.return_value = dict(parallel=8, stagger_ms=30, sent=1,
                                                         max_active=1, older_discarded=0)
        dispatch = self.enterContext(patch.object(control, "run_control", wraps=control.run_control))
        return dispatch, decisions

    def test_control_tracking_reaches_same_dispatch_and_stops_on_visible_goal(self):
        token = self.codex("start", **START)["session"]
        self.desktop.labels = [START["success_label"]]
        dispatch, decisions = self.control_boundary()
        for call in (self.codex, self.hermes):
            with self.subTest(adapter=call.__name__):
                dispatch.reset_mock()
                decisions.reset_mock()
                result = call("control", session=token, apply=False, **CONTROL)
                dispatch.assert_called_once_with(self.desktop.engine, dict(op="control", apply=False, **CONTROL))
                self.assertNotIn("error", result)
                self.assertEqual(result["stop"], "goal")
                self.assertEqual(result["matched"], START["success_label"])
                self.assertEqual(result["frames"], 0)
                self.assertEqual(result["ocr"]["scans"], 1)
                self.assertGreaterEqual(result["tracking"]["frames"], 1)
                decisions.assert_called_once()
                self.assertEqual(decisions.call_args.kwargs, {"parallel": 8, "stagger_ms": 30, "latency_target_ms": 750})
                self.assertEqual(result["requests"], decisions.return_value.report.return_value)
                decisions.return_value.report.assert_called_once_with()
                decisions.return_value.offer.assert_called_once()
                decisions.return_value.close.assert_called_once()
        self.assertNotIn("arm", self.desktop.calls)
        self.assertFalse(self.desktop.input)

    def test_control_rejects_unapproved_option_or_tracking_key_before_arming(self):
        token = self.hermes("start", **START)["session"]
        dispatch, decisions = self.control_boundary()
        extra = dict(keys=["left", "x"], description="Weitere Richtung")
        for call in (self.codex, self.hermes):
            for bad in (dict(CONTROL, options=[*CONTROL["options"], extra]),
                        dict(CONTROL, tracking=dict(CONTROL["tracking"], approach="x"))):
                with self.subTest(adapter=call.__name__, options=bad["options"]):
                    dispatch.reset_mock()
                    result = call("control", session=token, apply=True, **bad)
                    dispatch.assert_called_once_with(self.desktop.engine, dict(op="control", apply=True, **bad))
                    self.assertRegex(result["error"], r"(?i)freigabe|freigegeben")
            with self.subTest(adapter=call.__name__, parallel=17):
                result = call("control", session=token, apply=True, **dict(CONTROL, parallel=17))
                self.assertIn("parallel", result["error"])
            with self.subTest(adapter=call.__name__, too_slow=True):
                result = call("control", session=token, apply=True, **dict(CONTROL, max_age_ms=300))
                self.assertIn("latency_target_ms", result["error"])
        decisions.assert_not_called()
        self.desktop.engine.dll.sky_region_scaled.assert_not_called()
        self.assertNotIn("arm", self.desktop.calls)
        self.assertFalse(self.desktop.input)

    def test_goal_required_and_not_replaceable_in_pipeline(self):
        for call in (self.codex, self.hermes):
            for bad in (dict(window=WINDOW), dict(goal="Check"), dict(window="0.9", goal="Check"),
                        dict(START, activate=1), dict(START, unexpected=True)):
                self.assertIn("error", call("start", **bad))
        self.assertFalse(self.desktop.token)
        self.assertEqual(self.hermes("start", **START)["session"], SESSION)
        self.assertEqual(self.desktop.start_args, START)
        for call in (self.codex, self.hermes):
            self.assertIn("error", call("pipeline", session=SESSION, goal="Other"))
            self.assertIn("error", call("pipeline", session=SESSION, window=OTHER))
        self.assertFalse(self.desktop.input)

    def test_shared_session_across_adapters_keeps_goal_and_redacts_typed_text(self):
        token = self.codex("start", **START)["session"]
        typed = "Übung 中 🎨"
        plan = [CLICK, {"action": "type", "text": typed}, {"action": "key", "key": "shift+tab"},
                {"action": "focus", "window": OTHER}]
        result = self.hermes("run", session=token, apply=True, plan=plan)
        self.assertEqual(result["stream"]["window"], OTHER)
        self.assertEqual([x["action"] for x in result["steps"]], ["click", "type", "key", "focus"])
        self.assertEqual(self.desktop.input, [
            ("send", dict(kind="click", x=70, y=40, ticks=0)),
            ("keyboard", dict(text=typed)), ("keyboard", dict(codes=[16, 9]))])
        self.assertNotIn(typed, json.dumps(result, ensure_ascii=False))
        self.desktop.labels = ["Übersicht"]
        answer = {"answers": {"state": {"choice": "DONE", "probabilities": {"DONE": .97, "ACT": .03}}}}
        with patch("skydive_pipeline.decision.post", return_value=answer) as post:
            after = self.codex("observe", session=token, verify_goal=True, assess="Check visible label")
        self.assertTrue(after["verification"]["matched"])
        self.assertEqual(after["assessment"]["state"], "DONE")
        state = post.call_args.args[2]["state"]
        self.assertEqual(state["goal"], START["goal"])
        self.assertEqual(state["context"]["recent_actions"], ["click", "type", "key", "focus"])
        self.assertEqual(state["context"]["success_label"], START["success_label"])
        self.assertNotIn(typed, json.dumps(state, ensure_ascii=False))
        self.assertEqual(self.codex("status", session=token)["task"]["actions"], 4)
        self.assertTrue(self.hermes("stop", session=token)["stopped"])
        self.assertIn("error", self.codex("run", session=token, apply=True, plan=[CLICK]))
        self.assertEqual(len(self.desktop.input), 3)

    @staticmethod
    def proposed_answer(index):
        states = ("ACT", "WAIT", "DONE", "REPLAN", "SAFETY_BLOCK")
        choice = states[index % len(states)]
        scores = dict.fromkeys(states, 0.)
        scores[choice] = (80 + index) / 100
        scores[states[(index + 1) % len(states)]] = (20 - index) / 100
        return dict(choice=choice, confidence=scores[choice], probabilities=scores)

    def test_continuous_proposals_cross_both_adapters_without_a_second_watch(self):
        suggestions=[f"Öffne die Ansicht {i}" for i in range(16)]
        cfg={k:v for k,v in START.items() if k!="model_watch"}
        cfg["assessments"]=suggestions
        for call in (self.codex,self.hermes):
            with self.subTest(adapter=call.__name__):
                result=call("start",**cfg)
                self.assertEqual(self.desktop.start_args,cfg)
                self.assertNotIn("assessments",result["stream"])
                self.assertTrue(call("stop",session=result["session"])["stopped"])
                self.assertIn("error",call("start",**START,assessments=suggestions))
        self.assertFalse(self.desktop.input)

    def test_assessments_share_one_image_and_restore_proposal_order(self):
        token = self.hermes("start", **START)["session"]
        tools = self.rpc(dict(jsonrpc="2.0", id=2, method="tools/list"))["result"]["tools"]
        observe = next(t for t in tools if t["name"] == "skyuse_observe")
        schema = observe["inputSchema"]["properties"]["assessments"]
        hermes = self.registry["skyuse_observe"]["schema"]["parameters"]
        self.assertEqual(schema, hermes["properties"]["assessments"])
        self.assertEqual((schema["minItems"], schema["maxItems"]), (1, 16))
        for call in (self.codex, self.hermes):
            for count in (8, 16):
                with self.subTest(adapter=call.__name__, count=count):
                    proposals = [f"Prüfe Auswahl {i:02d}" for i in range(count)]
                    answers = {f"Q{i}": self.proposed_answer(i) for i in reversed(range(count))}
                    if count == 16:
                        answers = [dict(name=k, **v) for k, v in answers.items()]
                    self.desktop.calls.clear()
                    with patch("skydive_pipeline.decision.post", return_value={"answers": answers}) as post:
                        result = call("observe", session=token, assessments=proposals)
                    self.assertNotIn("error", result)
                    self.assertNotIn("next", result)
                    self.assertEqual(self.desktop.calls.count("vision"), 1)
                    self.assertNotIn("arm", self.desktop.calls)
                    post.assert_called_once()
                    _, route, payload = post.call_args.args
                    self.assertEqual(route, "/v1/systemone")
                    self.assertEqual(payload["images"], ["data:image/jpeg;base64,AA=="])
                    self.assertEqual(payload["state"]["goal"], START["goal"])
                    self.assertEqual(len(payload["questions"]), count)
                    assessment = result["assessment"]
                    self.assertTrue(assessment["advisory"])
                    self.assertEqual((assessment["frame"], assessment["model_requests"]), (3, 1))
                    self.assertEqual(len(assessment["items"]), count)
                    for i, proposal in enumerate(proposals):
                        self.assertIn(proposal, payload["questions"][f"Q{i}"]["instructions"])
                        expected = self.proposed_answer(i)
                        self.assertEqual(assessment["items"][i], dict(index=i, state=expected["choice"],
                                                                     scores=expected["probabilities"]))
                        self.assertNotIn(proposal, json.dumps(result, ensure_ascii=False))
        self.assertFalse(self.desktop.input)

    def test_assessments_invalid_requests_never_reach_model(self):
        token = self.codex("start", **START)["session"]
        cases = [dict(session=token, assessments=items) for items in (
            [], [""], ["  "], [None], ["x" * 181], ["Aktion", " Aktion "],
            [str(i) for i in range(17)], [str(i) + "x" * 130 for i in range(16)])]
        cases.extend([dict(assessments=["Prüfung"]),
                      dict(session=token, assess="Einzelprüfung", assessments=["Prüfung"])])
        with patch("skydive_pipeline.decision.post") as post:
            for call in (self.codex, self.hermes):
                for i, args in enumerate(cases):
                    with self.subTest(adapter=call.__name__, case=i):
                        self.assertIn("error", call("observe", **args))
            post.assert_not_called()
        self.assertNotIn("arm", self.desktop.calls)
        self.assertFalse(self.desktop.input)

    def test_assessments_reject_missing_or_conflicting_model_answers(self):
        token = self.codex("start", **START)["session"]
        first, second = self.proposed_answer(0), self.proposed_answer(1)
        duplicate = [dict(name="Q0", **first), dict(name="Q1", **second), dict(name="Q0", **second)]
        for call in (self.codex, self.hermes):
            for case, reply in (("absent", {}), ("missing", {"answers": {"Q0": first}}),
                                ("conflicting", {"answers": duplicate})):
                with self.subTest(adapter=call.__name__, case=case):
                    with patch("skydive_pipeline.decision.post", return_value=reply) as post:
                        result = call("observe", session=token, assessments=["Prüfe A", "Prüfe B"])
                    post.assert_called_once()
                    self.assertIn("error", result)
                    self.assertNotIn("assessment", result)
        self.assertNotIn("arm", self.desktop.calls)
        self.assertFalse(self.desktop.input)

    def test_bad_plan_cannot_apply_a_valid_prefix(self):
        token = self.hermes("start", **START)["session"]
        self.desktop.calls.clear()
        for call in (self.codex, self.hermes):
            for bad in ({"action": "hold", "keys": ["x", "X"], "duration_ms": 150},
                        {"action": "hold", "keys": ["x"], "duration_ms": 2601},
                        {"action": "type", "text": "line\nbreak"},
                        {"action": "key", "key": "alt+tab"}, {"target": "No action"}):
                self.assertIn("error", call("run", session=token, apply=True, plan=[CLICK, bad]))
            self.assertIn("error", call("run", session=token, plan=[CLICK]))
            self.assertIn("error", call("run", session=token, apply=1, plan=[CLICK]))
        self.assertNotIn("arm", self.desktop.calls)
        self.assertFalse(self.desktop.input)

    def test_preview_click_and_key_hold_never_arm_or_send(self):
        token = self.codex("start", **START)["session"]
        for call in (self.codex, self.hermes):
            result = call("run", session=token, apply=False, plan=[CLICK,
                          {"action": "hold", "keys": ["x", "y"], "duration_ms": 160}])
            self.assertEqual([s["applied"] for s in result["steps"]], [False, False])
        self.assertNotIn("arm", self.desktop.calls)
        self.assertFalse(self.desktop.input)

    def test_background_requires_explicit_focus_before_first_input(self):
        self.desktop.foreground = False
        token = self.hermes("start", **dict(START, activate=False))["session"]
        blocked = self.codex("run", session=token, apply=True, plan=[CLICK])
        self.assertEqual(blocked["code"], "focus_required")
        self.assertEqual(blocked["focus_step"], {"action": "focus", "window": WINDOW})
        self.assertFalse(self.desktop.input)
        good = self.hermes("run", session=token, apply=True, plan=[blocked["focus_step"], CLICK])
        self.assertEqual(good["input_state"], "foreground")
        self.assertEqual(len(self.desktop.input), 1)

    def test_blocked_owner_never_suggests_focusing_the_main_window(self):
        self.desktop.foreground = False
        token = self.hermes("start", **dict(START, activate=False))["session"]
        for state in ("owner_disabled", "window_changed", "unverified_dialog", "owned_dialog"):
            self.modal.return_value = {"state": state}
            with self.subTest(state=state):
                result = self.codex("run", session=token, apply=True, plan=[CLICK])
                self.assertEqual(result["code"], "dialog_pending")
                self.assertEqual(result["input_state"], "dialog_pending")
                self.assertNotIn("focus_step", result)
                self.assertTrue(result["check_effect_before_retry"])
                self.assertFalse(self.desktop.input)
        self.modal.assert_called_with(WINDOW)

    def test_identical_ui_wrappers_resolve_once_in_both_clients(self):
        token = self.hermes("start", **START)["session"]
        self.desktop.labels=["Öffnen","Öffnen"]
        for i,call in enumerate((self.codex,self.hermes),1):
            result=call("run",session=token,apply=True,plan=[CLICK])
            self.assertEqual(result["steps"][0]["point"], [70,40])
            self.assertEqual(len(self.desktop.input),i)

    def test_duplicate_or_changed_target_never_clicked(self):
        token = self.hermes("start", **START)["session"]
        self.desktop.label_gap = 100  # distinct buttons with the same label
        for count, change in ((2, 0.), (1, .7)):
            self.desktop.labels = ["Öffnen"] * count
            self.desktop.change = change
            for call in (self.codex, self.hermes):
                result = call("run", session=token, apply=True, plan=[CLICK])
                self.assertIn("error", result)
                self.assertTrue(result["stopped"])
                self.assertTrue(result["check_effect_before_retry"])
        self.assertFalse(self.desktop.input)

    def test_critical_label_stops_before_input_and_explains_without_echo(self):
        token=self.codex("start",**START)["session"]
        for caller in (self.codex,self.hermes):
            for label,kind in (("Post","send"),("Checkout","pay"),("Remove","delete"),("Shutdown","system")):
                action=dict(CLICK,target=label+" fixture text")
                result=caller("run",session=token,apply=True,plan=[action,CLICK])
                self.assertEqual(result["code"],"confirmation_required")
                self.assertTrue(result["requires_user_confirmation"])
                self.assertEqual(result["effect"],kind)
                self.assertEqual(result["source"],"request")
                self.assertNotIn("fixture text",json.dumps(result))
                self.assertFalse(result["steps"])
        self.assertFalse(self.desktop.input)

    def test_dry_run_reports_plan_positions_without_waiting_for_or_exposing_targets(self):
        token=self.codex("start",**START)["session"]
        plan=[CLICK,dict(CLICK,target="Post private content",wait_ms=8000),dict(action="type",text="Purchase sensitive")]
        for caller in (self.codex,self.hermes):
            with patch.object(self.desktop.engine,"execute_step") as execute:
                result=caller("run",session=token,apply=False,plan=plan)
            execute.assert_not_called()
            self.assertTrue(result["preview_only"] and result["requires_user_confirmation"])
            self.assertEqual(result["code"],"confirmation_required")
            self.assertEqual(result["critical_steps"],[dict(step=2,effect="send"),dict(step=3,effect="pay")])
            self.assertNotRegex(json.dumps(result),"private content|sensitive")
            self.assertFalse(result["steps"])
        self.assertFalse(self.desktop.input)

    def test_dry_run_checks_resolved_label_and_preserves_no_secret(self):
        token=self.codex("start",**START)["session"]
        with patch.object(self.desktop.engine,"locate",return_value=((57,40),dict(label="Checkout private data"))):
            result=self.codex("run",session=token,apply=False,plan=[CLICK])
        self.assertTrue(result["preview_only"])
        self.assertEqual(result["source"],"visible_label")
        self.assertEqual(result["critical_steps"],[dict(step=1,effect="pay")])
        self.assertNotIn("private data",json.dumps(result))
        self.assertFalse(self.desktop.input)

    def test_preflight_sees_modified_keys_before_focus_both_clients(self):
        token = self.codex("start",**START)["session"]
        plan = [dict(action="focus",window=START["window"]),CLICK,
                dict(action="key",key="ctrl + ENTER"),dict(action="key",key="SHIFT+delete"),
                dict(action="key",key="ctrl + z"),dict(action="type",text="post private")]
        for caller in (self.codex,self.hermes):
            with patch.object(self.desktop.engine,"execute_step") as execute:
                result = caller("run",session=token,apply=True,plan=plan)
            execute.assert_not_called()
            self.assertTrue(result["preflight"])
            self.assertEqual(result["critical_steps"],[dict(step=i,effect=k) for i,k in
                              enumerate(("send","delete","delete","send"),3)])
            self.assertFalse(result["steps"] or result["check_effect_before_retry"])
            self.assertNotIn("private",json.dumps(result))

    def test_label_detected_only_at_runtime_keeps_prior_receipts_and_no_private_text(self):
        token=self.codex("start",**START)["session"]
        for caller in (self.codex,self.hermes):
            with patch.object(self.desktop.engine,"locate",return_value=((57,40),dict(label="Checkout private"))):
                result=caller("run",session=token,apply=True,plan=[dict(action="key",key="left"),CLICK])
            self.assertFalse(result["preflight"] or result["preview_only"])
            self.assertEqual(result["critical_steps"],[dict(step=2,effect="pay")])
            self.assertTrue(result["check_effect_before_retry"] and result["steps"][0]["applied"])
            self.assertNotIn("private",json.dumps(result))
        self.assertEqual(len(self.desktop.input),2)

    def test_manual_takeover_disarms_and_skips_later_inputs(self):
        token = self.codex("start", **START)["session"]
        self.desktop.interrupt_hold = True
        plan = [{"action": "hold", "keys": ["x", "y"], "duration_ms": 100}, CLICK]
        result = self.hermes("run", session=token, apply=True, plan=plan)
        self.assertTrue(result["stopped"])
        self.assertEqual(result["code"], "manual_stop")
        self.assertTrue(result["requires_user_resume"])
        self.assertNotIn("focus_step", result)
        self.assertTrue(result["check_effect_before_retry"])
        self.assertEqual(self.desktop.calls[-1], "disarm")
        self.assertEqual([kind for kind, args in self.desktop.input], ["chord"])
        self.assertIn("error", self.codex("run", session=token, apply=True, plan=[CLICK]))
        self.assertEqual(len(self.desktop.input), 1)

    def test_text_focus_and_takeover_preserve_receipts_without_offering_refocus(self):
        steps=[{"action":"key","applied":True,"input_frame":21}]
        for call in (self.codex,self.hermes):
            for error,code in (("Maus übernommen. Eingabe angehalten.","manual_stop"),
                               ("Esc gedrückt.","manual_stop"),
                               ("Fokuswechsel. Eingabe angehalten.","input_interrupted"),
                               ("Mausposition nicht prüfbar. Eingabe angehalten.","input_interrupted"),
                               ("Textfeld hat Fokus. Steuertaste zurückgehalten.","text_field_focused")):
                state=dict(error=error,steps=steps,stream={"window":WINDOW,"foreground":False},
                           focus_step={"action":"focus","window":WINDOW})
                with self.subTest(adapter=call.__name__,error=error), patch.object(
                        self.desktop,"client",return_value=state) as client:
                    result=call("run",session=SESSION,apply=True,plan=[CLICK])
                    client.assert_called_once()
                    self.assertEqual(result["code"],code)
                    self.assertTrue(result["stopped"] and result["check_effect_before_retry"])
                    self.assertEqual(result["steps"],steps)
                    self.assertNotIn("focus_step",result)
                    self.assertEqual(bool(result.get("requires_user_resume")),code=="manual_stop")
        self.assertFalse(self.desktop.input)

    def test_wrong_session_and_denied_access_do_not_retry(self):
        token = self.hermes("start", **START)["session"]
        for call in (self.codex, self.hermes):
            self.assertIn("error", call("run", session="db" * 12, apply=True, plan=[CLICK]))
            with patch.object(self.desktop, "client", side_effect=PermissionError) as attempt:
                self.assertIn("error", call("inspect", session=token, match="Öffnen"))
                attempt.assert_called_once()
        self.assertFalse(self.desktop.input)

    def test_hermes_rejects_mismatched_response_without_replaying(self):
        token = self.codex("start", **START)["session"]
        self.worker.stdin.write.side_effect = None
        self.worker.stdout.readline.return_value = b'{"id":-1,"result":{"content":[{"text":"{}"}]}}\n'
        self.assertIn("error", self.hermes("run", session=token, apply=True, plan=[CLICK]))
        self.worker.stdin.write.assert_called_once()
        self.worker.stdin.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
