"""Verify cropped MCP image responses against synthetic window data only."""
import base64
import ctypes
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image

with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
    import test_adapters as adapter_suite
    from test_adapters import DesktopBoundary, SCRIPTS, SESSION, WINDOW, load


REGION = [32, 24, 128, 72]


class PreviewBoundary(DesktopBoundary):
    def __init__(self, engine):
        super().__init__(engine)
        self.bounds = [0, 0, 640, 480]
        self.captures = []
        self.after_capture = lambda: None
        self.synthetic_image(REGION, (128, 72))

    def synthetic_image(self, region, size):
        image = Image.new("RGB", size, (20, 150, 220))
        image.paste((225, 65, 20), (0, 0, size[0] // 2, size[1]))
        buf = BytesIO()
        image.save(buf, format="JPEG")
        self.jpeg = base64.b64encode(buf.getvalue()).decode("ascii")
        self.box = list(region)

    def native(self, cmd, **args):
        if cmd == "vision":
            self.captures.append(args)
            raw = dict(frame=3, box=list(self.box), jpeg=self.jpeg)
            self.after_capture()
            return raw
        result = super().native(cmd, **args)
        if cmd == "stats":
            result["bounds"] = list(self.bounds)
        return result


class RegionPreviewTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", [str(SCRIPTS), *sys.path]))
        with patch.object(ctypes, "WinDLL", create=True, side_effect=lambda *a, **kw: Mock()):
            engine = load("engine", SCRIPTS / "engine.py")
        self.desktop = PreviewBoundary(engine)
        self.enterContext(patch.dict(sys.modules, engine=engine, sky=self.desktop))
        self.mcp = load("skytools", SCRIPTS / "skytools.py")
        self.desktop.start(window=WINDOW, goal="Check the selected area")
        engine.U.GetForegroundWindow.side_effect = lambda: 110 if self.desktop.foreground else 0
        self.blocked = []
        for name in ("assess", "assess_many"):
            self.blocked.append(self.enterContext(patch.object(
                engine.task, name, side_effect=AssertionError("Unexpected model request"))))
        self.blocked.append(self.enterContext(patch(
            "subprocess.Popen", side_effect=AssertionError("Unexpected process"))))
        self.blocked.append(self.enterContext(patch(
            "socket.socket.connect", side_effect=AssertionError("Unexpected network request"))))

    def tearDown(self):
        for method in self.blocked:
            method.assert_not_called()
        self.assertFalse(self.desktop.input)

    def observe(self, **args):
        params = dict(name="skydive_observe", arguments=dict(session=SESSION, **args))
        reply = self.mcp.reply(dict(jsonrpc="2.0", id=7, method="tools/call", params=params))
        content = reply["content"]
        self.assertEqual(content[0]["type"], "text")
        meta = json.loads(content[0]["text"])
        self.assertEqual(reply["isError"], "error" in meta)
        # The JPEG must never be embedded in the text, error or other metadata.
        outside = dict(reply, content=[part for part in content if part["type"] != "image"])
        text = json.dumps(outside)
        self.assertNotIn(self.desktop.jpeg[:40], text)
        self.assertNotIn(self.desktop.jpeg[-40:], text)
        self.assertNotIn("data:image/", text)
        self.assertNotIn('"jpeg"', json.dumps(meta))
        self.assertNotIn('"data"', json.dumps(meta))
        return meta, content

    def denied(self, **args):
        meta, content = self.observe(preview=True, **args)
        self.assertIn("error", meta)
        self.assertNotIn("preview", meta)
        self.assertEqual(len(content), 1)

    def test_preview_must_follow_the_selected_input_frame(self):
        wait=Mock(return_value={"frame":3,"change":.12})
        self.desktop.engine.live.wait=wait
        meta,content=self.observe(preview=True,region=REGION,after_frame=2,timeout_ms=41)
        self.assertEqual(meta["preview"]["frame"],3)
        self.assertEqual(wait.call_args.args[1:4],(2,0,.041))
        wait.return_value=None
        meta,content=self.observe(preview=True,region=REGION,after_frame=3,timeout_ms=1)
        self.assertTrue(meta["timed_out"])
        self.assertNotIn("preview",meta)
        self.assertEqual(len(content),1)
        self.assertEqual(len(self.desktop.captures),1)
        self.denied(region=REGION,after_frame=4)
        self.denied(region=REGION,after_frame=True)
        wait.return_value={"frame":3,"change":.5}
        self.denied(region=REGION,after_frame=3)
        wait.return_value={"frame":4,"change":.1}
        self.denied(region=REGION,after_frame=3)

    def check_preview(self, region, size):
        meta, content = self.observe(preview=True, region=region)
        self.assertNotIn("error", meta)
        self.assertEqual(self.desktop.captures, [dict(region=region, size=1024)])
        self.assertRegex(meta["preview"].pop("anchor"),r"^[0-9a-f]{16}$")
        self.assertEqual(meta["preview"], dict(region=region, frame=3, width=size[0],
                                              height=size[1], mimeType="image/jpeg"))
        self.assertEqual([item["type"] for item in content], ["text", "image"])
        self.assertEqual(content[1]["mimeType"], "image/jpeg")
        raw = base64.b64decode(content[1]["data"], validate=True)
        with Image.open(BytesIO(raw)) as image:
            self.assertEqual((image.format, image.mode, image.size), ("JPEG", "RGB", size))
            self.assertGreater(image.getpixel((size[0] // 4, size[1] // 2))[0], 200)
            self.assertGreater(image.getpixel((size[0] * 3 // 4, size[1] // 2))[2], 200)

    def test_preview_is_optional_and_default_responses_stay_text_only(self):
        tools = self.mcp.reply({"method": "tools/list"})["tools"]
        schema = next(t["inputSchema"] for t in tools if t["name"] == "skydive_observe")
        self.assertEqual(schema["properties"]["preview"]["type"], "boolean")
        self.assertNotIn("preview", schema["required"])
        for args in ({}, dict(region=REGION), dict(region=REGION, preview=False)):
            with self.subTest(args=args):
                meta, content = self.observe(**args)
                self.assertNotIn("error", meta)
                self.assertNotIn("preview", meta)
                self.assertEqual(len(content), 1)
        self.assertFalse(self.desktop.captures)

    def test_requested_crop_is_the_only_image(self):
        self.check_preview(REGION, (128, 72))

    def test_scaled_jpeg_dimensions_are_distinct_from_window_coordinates(self):
        region = [24, 96, 1280, 640]
        self.desktop.bounds = [0, 0, 2560, 1440]
        self.desktop.synthetic_image(region, (1024, 512))
        self.check_preview(region, (1024, 512))

    def test_missing_full_or_invalid_region_never_reaches_capture(self):
        self.denied()
        for region in ([], [0, 0, 640, 480], [0, 0, 128], [-1, 8, 30, 30],
                       [0, 0, 0, 40], [0, 0, 40, 0], [600, 0, 41, 90],
                       [0, 460, 45, 21], [False, 1, 50, 25], [0, 0, 50.5, 25]):
            with self.subTest(region=region):
                self.denied(region=region)
        self.assertFalse(self.desktop.captures)

    def test_preview_cannot_invoke_single_or_batch_assessment(self):
        for fields in (dict(assess="Select"), dict(assessments=["Select", "Wait"])):
            with self.subTest(fields=fields):
                self.denied(region=REGION, **fields)
        self.assertFalse(self.desktop.captures)

    def test_background_window_never_reaches_capture(self):
        self.desktop.foreground = False
        self.denied(region=REGION)
        self.assertFalse(self.desktop.captures)

    def test_focus_loss_during_capture_discards_the_image(self):
        self.desktop.after_capture = lambda: setattr(self.desktop, "foreground", False)
        self.denied(region=REGION)
        self.assertEqual(len(self.desktop.captures), 1)

    def test_manual_stop_prevents_capture(self):
        self.desktop.interrupted = True
        self.denied(region=REGION)
        self.assertFalse(self.desktop.captures)

    def test_manual_stop_during_capture_discards_the_image(self):
        self.desktop.after_capture = lambda: setattr(self.desktop, "interrupted", True)
        self.denied(region=REGION)
        self.assertEqual(len(self.desktop.captures), 1)

    def test_native_crop_must_match_requested_region(self):
        self.desktop.box[0] += 1
        self.denied(region=REGION)
        self.assertEqual(len(self.desktop.captures), 1)


class HermesRegionPreviewTests(unittest.TestCase):
    def test_registered_handler_returns_image_only_for_explicit_valid_crop(self):
        # Reuse the adapter fixture without inheriting or rerunning its test cases.
        fixture = adapter_suite.Adapters()
        self.addCleanup(fixture.doCleanups)
        with patch.object(adapter_suite, "DesktopBoundary", PreviewBoundary):
            fixture.setUp()
        fixture.desktop.start(window=WINDOW, goal="Check the selected area")
        observe = fixture.registry["skydive_observe"]["handler"]
        args = dict(session=SESSION, region=REGION)
        normal = observe(args)
        self.assertIsInstance(normal, str)
        self.assertNotIn("error", json.loads(normal))
        self.assertNotIn("preview", json.loads(normal))
        self.assertFalse(fixture.desktop.captures)

        payload = observe(dict(args, preview=True))
        self.assertIsInstance(payload, dict)
        self.assertIs(payload["_multimodal"], True)
        summary = payload["text_summary"]
        self.assertEqual(json.loads(summary)["preview"]["region"], REGION)
        self.assertNotIn("data:image/", summary)
        self.assertNotIn(fixture.desktop.jpeg[:40], summary)
        text, image = payload["content"]
        self.assertEqual(text, dict(type="text", text=summary))
        self.assertEqual(image["type"], "image_url")
        url = image["image_url"]["url"]
        prefix, encoded = url.split(",", 1)
        self.assertEqual(prefix, "data:image/jpeg;base64")
        self.assertEqual(encoded, fixture.desktop.jpeg)

        fixture.desktop.foreground = False
        denied = observe(dict(args, preview=True))
        self.assertIsInstance(denied, str)
        self.assertIn("error", json.loads(denied))
        self.assertNotIn(fixture.desktop.jpeg[:40], denied)
        self.assertEqual(fixture.desktop.captures, [dict(region=REGION, size=1024)])
        self.assertFalse(fixture.desktop.input)


if __name__ == "__main__":
    unittest.main()
