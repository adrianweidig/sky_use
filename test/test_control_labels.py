"""Offline control-loop tests with actual label matching and a gated OCR worker."""
from pathlib import Path
import sys
from threading import Event, Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import control
from skydive_pipeline.task import Task

REGION = [0, 0, 32, 24]
REQUEST = dict(apply=True, duration_ms=5000, allowed=["left", "right"],
               options=[dict(description="Links bewegen", keys=["left"]),
                        dict(description="Rechts bewegen", keys=["right"])],
               region=REGION, goal_region=REGION, stop_region=REGION, stop_labels=["Pause"])


class SyntheticWindow:
    """Offer a fresh, alternating key decision per numbered, artificial frame."""
    def __init__(self):
        cfg = SimpleNamespace(decision_mode="model", decision=SimpleNamespace(model="test"),
                              min_confidence=.65, min_margin=.15)
        self.task = Task("Öffne die Übersicht", cfg, "Übersicht")
        self.live = True
        self.U = SimpleNamespace(GetForegroundWindow=lambda: 17,
                                 GetWindowTextW=lambda _, buf, n: setattr(buf, "value", "Test"))
        self.dll = SimpleNamespace(sky_watch=lambda _: False, sky_region_scaled=Mock(side_effect=self.read))
        self.model = SimpleNamespace(error=None, stopped=False, lock=Lock(), result=None,
                                     offer=self.offer, close=Mock(), report=lambda: {})
        self.monitor = None
        self.labels = []
        self.started, self.release = Event(), Event()
        self.calls, self.keys, self.pending_frames = [], [], []

    @staticmethod
    def ensure(ok, message):
        if not ok:
            raise ValueError(message)

    window_id = staticmethod(lambda window: {"hwnd": 17})
    norm = staticmethod(lambda s: " ".join(s.casefold().split()))
    number = staticmethod(lambda value, *args: value)
    holdcodes = staticmethod(lambda keys: [{"left": 37, "right": 39}[k] for k in keys])
    notice = staticmethod(lambda *args: None)

    def native(self, cmd, **args):
        self.calls.append(cmd)
        if cmd == "stats":
            return dict(window="17.4", foreground=True, generation=1, bounds=REGION)
        if cmd == "ocr":
            if self.calls.count("ocr") == 1:
                return {"targets": [dict(label=s) for s in self.labels]}
            self.started.set()
            if not self.release.wait(3):
                raise TimeoutError("The controller did not process frames while OCR was pending")
            return {"targets": [dict(label="Pause")]}
        if cmd == "chord":
            self.keys.append((self.frame, args["codes"], self.monitor.match))
        elif cmd not in ("arm", "disarm", "forget"):
            raise AssertionError(cmd)

    def read(self, generation, previous, x, y, w, h, dw, dh, pixels, length, age):
        self.frame = previous + 1
        if self.frame == 2 and not self.started.wait(2):
            raise TimeoutError("The second scan never started")
        pixels[0] = self.frame
        choice = "A0" if self.frame % 2 else "A1"
        scores = dict(A0=.01, A1=.01, WAIT=.01, STOP=.01)
        scores[choice] = .97
        answer = dict(choice=choice, confidence=.97, probabilities=scores)
        self.model.result = (control.clock(), self.frame, answer, 1.)
        return self.frame

    def offer(self, source, at, state):
        if self.started.is_set() and not self.release.is_set():
            self.pending_frames.append((source.frame, source.pixels[0]))
        if source.frame == 5:
            # Publish the stop between the loop's first check and the attempted key change.
            self.release.set()
            self.monitor.worker.join(2)
            if self.monitor.match != ("stop_label", "Pause"):
                raise AssertionError("The pending label was not published before the write")


class ControlLabels(unittest.TestCase):
    def test_grouped_stop_can_only_revoke(self):
        def scan(phrase,line,why="stop_label"):
            engine=SyntheticWindow()
            engine.labels=[line]
            monitor=control.LabelMonitor(engine,lambda:True,[(REGION,[phrase],why)])
            monitor.scan()
            return monitor.check()
        self.assertEqual(scan("Cancel","CANCEL I OK"),("stop_label","Cancel"))
        self.assertEqual(scan("Stop [x]","ok | STOP [x]"),("stop_label","Stop [x]"))
        self.assertIsNone(scan("Pause","Pausenmenü"))
        self.assertIsNone(scan("Ende","Wochenende"))
        self.assertIsNone(scan("Ende","Ende | Weiter","goal"))
        self.assertEqual(scan("Frei","Nicht frei","active"),("active_label_missing",None))

    def setUp(self):
        self.window = SyntheticWindow()
        native = self.enterContext(patch("skydive_pipeline.native.Native"))
        native.return_value.context.return_value = {"app": "example.exe"}
        self.enterContext(patch.object(control, "Decisions", return_value=self.window.model))
        monitor = control.LabelMonitor

        def capture(*args):
            self.window.monitor = monitor(*args)
            return self.window.monitor

        self.enterContext(patch.object(control, "LabelMonitor", side_effect=capture))

    def initial(self, labels, reason, matched):
        self.window.labels = labels
        result = control.run_control(self.window, REQUEST)
        self.assertEqual((result["stop"], result["matched"]), (reason, matched))
        self.assertEqual(result["applied"], 0)
        self.assertEqual(self.window.keys, [])
        self.assertEqual(result["ocr"]["scans"], 1)  # Both rules share one region.
        self.assertEqual(self.window.calls.count("forget"), 1)
        self.assertEqual(self.window.calls[-1], "disarm")
        self.assertFalse(self.window.task.control_running.is_set())

    def test_initial_stop_takes_precedence_over_visible_goal(self):
        self.initial(["Übersicht", " PAUSE "], "stop_label", "Pause")

    def test_interruption_reports_native_cause_without_more_input(self):
        stub = Mock()
        stub.native.side_effect = [RuntimeError("Maus übernommen."), {"foreground":False}, {"foreground":True}]
        for reason in ("Maus übernommen", "Fokuswechsel", "Fenstertitel"):
            with self.assertRaisesRegex(RuntimeError, reason):
                control.explain_stop(stub)
        self.assertEqual(stub.native.call_count, 3)
        self.assertTrue(all(c.args == ("stats",) for c in stub.native.call_args_list))

    def test_initial_ambiguous_goal_does_not_authorize_an_input_or_success(self):
        self.initial(["Übersicht", "  ÜBERSICHT "], "ambiguous_goal", "Übersicht")

    def test_require_visible_active_state_before_first_key(self):
        for labels,reason in (([], "active_label_missing"), (["UNKNOWN"], "active_label_missing"),
                              (["Ready","READY"], "ambiguous_active_label"),
                              (["Übersicht"], "goal"), (["Pause", "Ready"], "stop_label")):
            with self.subTest(labels=labels):
                self.window.calls.clear()
                self.window.frame=0
                self.window.labels=labels
                result=control.run_control(self.window,dict(REQUEST,active_label="Ready",active_region=REGION))
                self.assertEqual(result["stop"],reason)
                self.assertEqual(self.window.keys,[])
                self.assertEqual(result["ocr"]["scans"],1)

    def test_malformed_active_label_stops_before_arming(self):
        for opts in (dict(active_region=REGION),dict(active_label="   "),
                     dict(active_label="Pause"),dict(active_label="Übersicht")):
            with self.assertRaises(ValueError):
                control.run_control(self.window,dict(REQUEST,**opts))
        self.assertNotIn("arm",self.window.calls)

    def test_active_band_shares_scan_and_reaches_stop(self):
        self.window.labels=["  READY  "]
        result=control.run_control(self.window,dict(REQUEST,active_label="Ready"))
        self.assertEqual(result["stop"],"stop_label")
        self.assertEqual(result["applied"],4)
        self.assertEqual(result["ocr"]["scans"],2)

    def test_delayed_second_scan_allows_fresh_frames_and_blocks_pending_key_on_stop(self):
        w = self.window
        result = control.run_control(w, REQUEST)
        self.assertEqual((result["stop"], result["matched"]), ("stop_label", "Pause"))
        self.assertEqual(w.pending_frames, [(2, 2), (3, 3), (4, 4), (5, 5)])
        self.assertEqual(w.keys, [(1, [37], None), (2, [39], None),
                                  (3, [37], None), (4, [39], None)])
        self.assertEqual(result["applied"], 4)
        self.assertEqual(result["model_choices"], {"A0":3,"A1":2})
        self.assertEqual(result["decisions"], {"approved":5})
        self.assertEqual(result["ocr"]["scans"], 2)
        self.assertEqual(w.calls.count("forget"), 2)
        self.assertEqual(w.calls[-1], "disarm")
        self.assertFalse(w.monitor.worker.is_alive())
        self.assertFalse(w.task.control_running.is_set())
        w.model.close.assert_called_once()

    def test_decision_counts_distinguish_wait_expiry_and_weak_signals(self):
        cfg = self.window.task.settings
        for choice, score, age, expected in (("WAIT",.9,8,"model_wait"),
                                              ("A0",.9,1001,"expired"),
                                              ("A0",.52,10,"low_confidence"),
                                              ("A0",.9,8,"approved"),
                                              ("hidden provider string",.9,5,"invalid")):
            answer = dict(choice=choice, probabilities={choice:score,"A1":1-score})
            options = {"A1":["right"], "A0":["left"]}
            keys = control.authorized_keys(answer, options, {"left","right"}, age)
            info = control.decision_summary(answer, options, keys, age, 1000, cfg)
            self.assertEqual(info["decision"], expected)
            self.assertNotIn("hidden provider string", str(info))
        cfg.min_confidence = .5
        info = control.decision_summary(dict(choice="A0", probabilities={"A0":.55,"A1":.45}),
                                        options, (), 10, 1000, cfg)
        self.assertEqual(info["decision"], "small_margin")


if __name__ == "__main__":
    unittest.main()
