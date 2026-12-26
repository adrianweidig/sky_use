"""Windows in-process access contract with synthetic handles, sessions and responses."""
import ctypes
import importlib.util
from pathlib import Path
import sys
from types import MethodType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
WINDOW = "11.22"
REGION = [5, 6, 100, 40]


def load(name):
    spec = importlib.util.spec_from_file_location("_test_local_" + name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


class LocalReader(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", [str(SCRIPTS), *sys.path]))
        self.enterContext(patch.object(ctypes, "WinDLL", create=True, side_effect=AssertionError("native DLL")))
        self.engine = engine = Mock(ensure=ensure, task=None)
        engine.dll.sky_watch.return_value = False
        engine.window_id.return_value = {"hwnd": 11, "pid": 22}
        engine.windows.return_value = [{"window": WINDOW, "app": "Synthetic"}]
        self.native = Mock(side_effect=AssertionError("native context"))
        self.frames = Mock()
        self.enterContext(patch.dict(sys.modules, {
            "engine": engine,
            "continuous": SimpleNamespace(NativeEncoder=Mock(side_effect=AssertionError("encoder"))),
            "skydive_pipeline.native": SimpleNamespace(Native=self.native),
            "skydive_pipeline.frames": SimpleNamespace(RegionStream=self.frames),
            "skydive_pipeline.memory_tasks": SimpleNamespace(after=lambda name, args, reply: reply),
            "risk": SimpleNamespace(SYSTEM_APPS=frozenset()),
        }))
        with patch.object(sys, "platform", "win32"):
            sky = load("sky")
            # Use the actual host dispatcher but never open a real session.
            self.worker = SimpleNamespace(stopped=Mock(), close=Mock(), open=Mock(side_effect=self.open),
                                          busy=False, until=0, access="control")
            self.worker.stopped.is_set.return_value = False
            self.worker.dispatch = MethodType(sky.Session.dispatch, self.worker)
            sky.Session = Mock(return_value=self.worker)
            self.access = sky.session_access
            sky.request = self.request = Mock(side_effect=self.reply)
            engine.request.side_effect = AssertionError("bypassed Session.dispatch")
            sys.modules["sky"] = sky
            with patch.object(Path, "is_file", return_value=False):
                sys.modules["skytools"] = self.tools = load("skytools")
            self.desktop = load("skyuse").Desktop()

    def open(self, window, activate, continuous, idle, *, access="control", **params):
        role = self.access.select(access, activate, permissions="task_permissions" in params)
        self.worker.access = "observe" if role == "auto" else role
        self.worker.idle = idle
        return dict(window=window, foreground=False, generation=4)

    def reply(self, request, *, observer):
        self.assertTrue(self.worker.busy)
        self.assertIs(observer, self.worker.access == "observe")
        state = dict(window=WINDOW, foreground=False, generation=4)
        if request["op"] == "stats":
            return state
        if request["op"] == "inspect":
            return dict(stream=state, count=1, targets=[dict(label="Next", box=REGION)])
        if request["op"] == "observe":
            return dict(stream=state, changed=False)
        if not observer and request["op"] == "run":
            return dict(stream=state, steps=[])
        self.fail("Forbidden operation reached the synthetic engine")

    def start(self, access="observe"):
        return self.desktop.invoke("skyuse_start", window=WINDOW, goal="Find Next", access=access)

    def assert_reader(self, result):
        for value in (result, result.get("stream", result)):
            self.assertEqual(value["access"], "observe")
            self.assertIs(value["input"], False)
            self.assertIs(value["read_only"], True)
            self.assertNotIn("focus_step", value)

    def test_scoped_reads_and_auto_fallback_report_actual_mode_and_never_request_focus(self):
        for mode in ("observe", "auto"):
            with self.subTest(mode=mode), self.desktop as desktop:
                opened = self.start(mode)
                self.assert_reader(opened)
                token = opened["session"]
                self.assertFalse(self.worker.open.call_args.args[1])
                self.assertEqual(desktop.invoke("skyuse_windows")["windows"][0]["window"], WINDOW)
                self.assert_reader(desktop.invoke("skyuse_status", session=token))
                seen = desktop.invoke("skyuse_inspect", session=token, region=REGION, ocr=True, match="Next")
                self.assert_reader(seen)
                self.assertEqual(seen["targets"][0]["label"], "Next")
                self.assert_reader(desktop.invoke("skyuse_observe", session=token, region=REGION))
                self.assertEqual(self.request.call_args_list, [
                    call({"op": "stats"}, observer=True),
                    call({"op": "inspect", "match": "Next", "region": REGION, "ocr": True}, observer=True),
                    call({"op": "observe", "region": REGION}, observer=True),
                ])
                self.request.reset_mock()
                self.assertFalse(self.worker.busy)
                self.assertGreater(self.worker.until, 0)
            self.assertIsNone(self.desktop.session)
            self.assertIsNone(self.desktop.token)
        self.assertEqual(self.worker.close.call_count, 2)
        self.engine.native.assert_not_called()

    def test_frames_remain_readable_without_input(self):
        self.start()
        self.engine.native.return_value = {"generation": 4}
        view = self.desktop.frames(REGION, size=(50, 20))
        self.assertIs(view, self.frames.return_value)
        self.frames.assert_called_once_with(self.engine.dll, 4, REGION, size=(50, 20))
        self.engine.native.assert_called_once_with("stats")

    def test_all_direct_mutating_or_unknown_operations_are_denied_by_the_worker(self):
        token = self.start()["session"]
        for op in ("run", "run_feedback", "run_route", "run_guarded", "run_task_click",
                   "run_simulation", "run_settled", "apps", "control", "pipeline", "hold", "unknown", None):
            with self.subTest(op=op), self.assertRaisesRegex(ValueError, "Nur Lesen"):
                self.desktop.client(token, dict(op=op, apply=True, access="control"))
            self.assertFalse(self.worker.busy)
        self.request.assert_not_called()
        self.engine.native.assert_not_called()
        self.assert_reader(self.desktop.client(token, {"op": "stats"}))

    def test_reader_cannot_use_unscoped_launch_or_hold_even_with_explicit_apply(self):
        self.start("auto")
        with patch.object(self.tools, "invoke", side_effect=AssertionError("unscoped action")):
            for name in ("skyuse_apps", "skydive_apps", "skyuse_demo", "skyuse_pipeline", "skyuse_run"):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Nur Lesen"):
                    self.desktop.invoke(name, apply=True)
        with self.assertRaisesRegex(ValueError, "Nur Lesen"):
            with self.desktop.hold(WINDOW, "Synthetic", ["space"], apply=True):
                self.fail("Reader acquired a key lease")
        self.assertFalse(self.desktop.armed)
        self.native.assert_not_called()
        self.engine.U.GetWindowTextW.assert_not_called()
        self.engine.native.assert_not_called()
        self.request.assert_not_called()

    def test_failed_open_and_wrong_token_do_not_bind_or_close_another_session(self):
        with self.assertRaisesRegex(ValueError, "Nur Lesen"):
            self.desktop.start(WINDOW, access="observe", activate=True)
        self.worker.close.assert_called_once_with()
        self.assertIsNone(self.desktop.session)
        self.assertIsNone(self.desktop.token)
        opened = self.start()
        with self.assertRaisesRegex(ValueError, "Unbekannte Sitzung"):
            self.desktop.client("wrong", dict(op="stop"))
        self.worker.close.assert_called_once_with()
        self.assertEqual(self.desktop.token, opened["session"])
        self.assertEqual(self.desktop.invoke("skyuse_stop", session=opened["session"]), {"stopped": True})
        self.assertEqual(self.worker.close.call_count, 2)

    def test_control_dispatch_preserves_existing_role_and_clears_busy_on_error(self):
        opened = self.start("control")
        self.assertEqual(opened["access"], "control")
        self.assertEqual(opened["stream"]["access"], "control")
        plan = dict(op="run", apply=False, plan=[])
        result = self.desktop.client(opened["session"], plan)
        self.request.assert_called_once_with(plan, observer=False)
        self.assertEqual(result["stream"]["access"], "control")
        self.assertNotIn("read_only", result)
        self.request.side_effect = RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.desktop.client(opened["session"], {"op": "stats"})
        self.assertFalse(self.worker.busy)
        self.engine.native.assert_not_called()


if __name__ == "__main__":
    unittest.main()
