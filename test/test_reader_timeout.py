"""Windows reader timeout recovery through the real engine and a synthetic DLL."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "test"), str(ROOT / "scripts")]
from test_transfer import engine_fixture
from skydive_pipeline.task import Task
import skytools


ROI = [50, 80, 200, 80]
LABEL = "Schließen"
TIMEOUT = "Windows-Suche abgebrochen oder Zeitlimit erreicht. OCR verwenden."
REQUEST = dict(op="inspect", match=LABEL, region=ROI)


def line(label, top=90):
    return dict(label=label, role="text", box=[60, top, 156, 16])


class ReaderTimeout(unittest.TestCase):
    def setUp(self):
        with patch("skydive_pipeline.motion.library", return_value=Mock()):
            self.engine = engine_fixture()
        self.engine.task = Task("Find the requested label", None)
        self.engine.dll.sky_call.side_effect = self.call
        self.engine.dll.sky_watch.side_effect = lambda _: int(self.stopped)
        self.reset()

    def reset(self):
        self.calls = []
        self.stats = dict(window="17.42", generation=4, frames=10, bounds=[5, 6, 640, 480], foreground=False)
        self.desktop = "interactive"
        self.stopped = False
        self.controls = dict(error=TIMEOUT, uia_timeout=True)
        self.ocr = dict(frame=10, targets=[line("  SCHLIESSEN  "), line("Schließen und löschen", 110),
                                          line("Entwurf schließen", 130)])
        self.during = {}

    def call(self, raw):
        args = json.loads(raw)
        cmd = args.pop("cmd")
        self.calls.append((cmd, args))
        if cmd in self.during:
            self.during[cmd]()
        if cmd == "desktop":
            result = {"desktop": self.desktop}
        elif cmd == "stats":
            result = self.stats
        elif cmd == "controls":
            result = self.controls
        elif cmd == "ocr":
            result = self.ocr
        elif cmd == "forget":
            result = {}
        else:
            self.fail("Unexpected native operation: " + cmd)
        return json.dumps(result)

    def read(self, request=REQUEST, *, observer=True):
        return self.engine.request(dict(request), observer=observer)

    def scans(self):
        return [(cmd, args.get("region")) for cmd, args in self.calls if cmd in ("controls", "ocr")]

    def rejected(self, request=REQUEST, *, observer=True, ocr_calls=0):
        with self.assertRaises((ValueError, RuntimeError, TimeoutError)):
            self.read(request, observer=observer)
        self.assertEqual([area for cmd, area in self.scans() if cmd == "ocr"], [ROI] * ocr_calls)
        self.assertFalse(self.engine.task.anchors.items)

    def test_confirmed_timeout_reads_exactly_the_same_crop_once_and_only_returns_the_exact_line(self):
        result = self.read()
        self.assertEqual(self.scans(), [("controls", ROI), ("ocr", ROI)])
        self.assertEqual((result["source"], result["fallback"]), ("ocr", "uia_timeout"))
        self.assertEqual(result["count"], 1)
        hit, = result["targets"]
        self.assertEqual(self.engine.norm(hit["label"]), self.engine.norm(LABEL))
        self.assertNotIn("anchor", hit)
        self.assertFalse(self.engine.task.anchors.items)
        self.assertFalse(result["stream"]["foreground"])
        self.assertNotIn("löschen", json.dumps(result, ensure_ascii=False))
        self.assertNotIn("Entwurf", str(result))
        self.assertEqual(self.calls[-1][0], "forget")

    def test_empty_ocr_result_is_final_and_a_new_frame_is_allowed(self):
        self.ocr = dict(frame=11, targets=[line("Schließen und löschen")])
        self.during["ocr"] = lambda: self.stats.update(frames=11)
        result = self.read()
        self.assertEqual(self.scans(), [("controls", ROI), ("ocr", ROI)])
        self.assertEqual((result["source"], result["fallback"]), ("ocr", "uia_timeout"))
        self.assertEqual((result["count"], result["targets"]), (0, []))
        self.assertNotIn("löschen", str(result))
        self.assertFalse(self.engine.task.anchors.items)

    def test_explicit_uia_missing_phrase_unbounded_scope_and_controller_never_recover(self):
        for request in (dict(REQUEST, ocr=False), dict(op="inspect", region=ROI),
                        dict(REQUEST, match=""), dict(REQUEST, match="  "),
                        dict(op="inspect", match=LABEL), dict(REQUEST, region=[0, 0, 640, 480]),
                        dict(REQUEST, region=[0, 0, 1, 200]), dict(REQUEST, region=[610, 40, 100, 60])):
            with self.subTest(request=request):
                self.reset()
                self.rejected(request)
        self.reset()
        self.rejected(observer=False)

    def test_error_text_busy_incomplete_or_truthy_marker_is_not_a_confirmed_timeout(self):
        for response in (dict(error=TIMEOUT, hresult=-2147467259),
                         dict(error="Windows-Suche noch belegt. OCR verwenden."),
                         dict(targets=[line(LABEL)], incomplete=True),
                         *(dict(error=TIMEOUT, uia_timeout=value) for value in (False, None, 1, "true"))):
            with self.subTest(response=response):
                self.reset()
                self.controls = response
                self.rejected()

    def test_stop_locked_desktop_and_identity_changes_before_or_during_ocr_reject_the_result(self):
        for phase in ("controls", "ocr"):
            for name, change in (
                ("stop", lambda: setattr(self, "stopped", True)),
                ("locked", lambda: setattr(self, "desktop", "locked")),
                ("window", lambda: self.stats.update(window="18.42")),
                ("generation", lambda: self.stats.update(generation=5)),
                ("bounds", lambda: self.stats.update(bounds=[6, 6, 640, 480])),
            ):
                with self.subTest(phase=phase, change=name):
                    self.reset()
                    self.during[phase] = change
                    self.rejected(ocr_calls=int(phase == "ocr"))

    def test_ocr_failure_and_stale_or_invalid_frame_are_never_retried(self):
        for response in (dict(error="OCR unavailable"), dict(targets=[line(LABEL)]),
                         *(dict(frame=value, targets=[line(LABEL)]) for value in (9, None, True, 10.5))):
            with self.subTest(response=response):
                self.reset()
                self.ocr = response
                self.rejected(ocr_calls=1)

    def test_ordinary_uia_and_explicit_ocr_retain_substring_search(self):
        self.controls = dict(targets=[line("Entwurf schließen")])
        ordinary = self.read()
        self.assertEqual(self.scans(), [("controls", ROI)])
        self.assertEqual(ordinary["count"], 1)
        self.assertNotIn("fallback", ordinary)
        self.reset()
        explicit = self.read(dict(REQUEST, ocr=True))
        self.assertEqual(self.scans(), [("ocr", ROI)])
        self.assertEqual(explicit["count"], 3)
        self.assertNotIn("fallback", explicit)

    def test_client_preserves_source_and_never_rescans_an_empty_recovery(self):
        for expected in (0, 1):
            with self.subTest(matches=expected):
                self.reset()
                if not expected:
                    self.ocr["targets"].pop(0)
                bridge = Mock()
                bridge.client.side_effect = lambda _token,req: self.read(req)
                reply = skytools.inspect_targets(bridge, "synthetic", REQUEST)
                self.assertEqual((reply["count"], reply["source"], reply["fallback"]),
                                 (expected, "ocr", "uia_timeout"))
                self.assertEqual(bridge.client.call_count, 1)
                self.assertEqual(self.scans(), [("controls", ROI), ("ocr", ROI)])

    def test_explicit_control_source_cannot_be_overridden_by_an_error_code(self):
        self.controls.update(hresult=-2147024891)
        self.rejected()

    def test_incomplete_ocr_never_returns_a_provisional_match(self):
        for change in (dict(truncated=True), dict(incomplete=True),
                       dict(targets=[line(LABEL)] * 400),
                       dict(targets=[dict(line(LABEL), truncated=True)])):
            with self.subTest(keys=tuple(change)):
                self.reset()
                self.ocr.update(change)
                self.rejected(ocr_calls=1)


if __name__ == "__main__":
    unittest.main()
