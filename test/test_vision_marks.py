"""Synthetic crops and mocked providers only. No desktop, clipboard, model or microphone."""
import base64
import csv
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageChops


HOME = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(HOME / "scripts"), *sys.path]):
    import skytools
    from skydive_pipeline.vision_marks import (
        MAX_MARKS, UNTRUSTED, check_marked_reply, mark_preview, validate_preview,
    )


def jpeg(size):
    out = BytesIO()
    Image.new("RGB", size, "#eff4ff").save(out, format="JPEG")
    return out.getvalue()


def line(label, box, **extras):
    return dict(label=label, role="text", box=box, **extras)


class RenderTests(unittest.TestCase):
    def test_downsampled_tags_align_with_their_original_window_pixels(self):
        image = jpeg((1024, 512))
        region = [340, 90, 2048, 1024]
        raw = [line("Result", [1100, 882, 126, 40]), line("Begin", [540, 190, 160, 60]),
               line("Begin", [540, 190, 160, 60])]
        marked, meta = mark_preview(image, region, raw)
        self.assertEqual(meta["warning"], UNTRUSTED)
        self.assertFalse(meta["marks_truncated"])
        self.assertEqual(meta["marks"], [
            dict(number=1, label="Begin", box=[540, 190, 160, 60], image_box=[100, 50, 80, 30]),
            dict(number=2, label="Result", box=[1100, 882, 126, 40], image_box=[380, 396, 63, 20]),
        ])
        with Image.open(BytesIO(marked)) as new, Image.open(BytesIO(image)) as old:
            self.assertEqual((new.format, new.size, new.mode), ("JPEG", (1024, 512), "RGB"))
            delta = ImageChops.difference(new, old)
            for x, y, w, h in (m["image_box"] for m in meta["marks"]):
                self.assertGreater(delta.crop((x-55, y, x, y+h)).getextrema()[0][1], 120)
                self.assertLess(delta.crop((x+10, y+5, x+w-10, y+h-5)).getextrema()[0][1], 15)

    def test_no_outside_half_clipped_or_private_text_and_no_raw_provider_fields(self):
        region = [200, 150, 400, 200]
        raw = [line("OUTSIDE", [8, 9, 23, 16]), line("PARTIAL", [190, 156, 100, 27]),
               line("PROTECTED", [340, 270, 102, 14], secure=True),
               dict(role="password", label="PRIVATE", box=[240, 218, 90, 12]),
               line("OK\u2066\r\n42", [410, 180, 90, 16], internal="HIDDEN", anchor="PIN"),
               line("INVALID", [True, 123, 80, 10])]
        _, meta = mark_preview(jpeg((400, 200)), region, raw)
        self.assertTrue(meta["marks_truncated"])
        self.assertEqual([m["label"] for m in meta["marks"]], ["OK 42"])
        for word in ("OUTSIDE", "PARTIAL", "PROTECTED", "PRIVATE", "HIDDEN", "PIN", "INVALID"):
            self.assertNotIn(word, json.dumps(meta))

    def test_bounds_no_room_and_dense_page_do_not_cover_text(self):
        for size in (8, 64):
            _, meta = mark_preview(jpeg((size, size)), [0, 0, size, size],
                                   [line("Full", [0, 0, size, size])])
            self.assertEqual(meta["marks"], [])
            self.assertTrue(meta["marks_truncated"])
        raw = [line(str(i), [100 + 180 * (i % 5), 50 + 50 * (i // 5), 95, 20]) for i in range(90)]
        _, meta = mark_preview(jpeg((1024, 1024)), [0, 0, 1024, 1024], raw)
        self.assertEqual([m["number"] for m in meta["marks"]], list(range(1, MAX_MARKS + 1)))
        self.assertTrue(meta["marks_truncated"])

    def test_font_baselines_do_not_scramble_neighboring_table_cells(self):
        labels = [line("Third", [500, 60, 92, 23]), line("Second", [300, 58, 60, 24]),
                  line("First", [90, 62, 42, 22]), line("Fourth", [80, 110, 75, 20])]
        _, meta = mark_preview(jpeg((650, 200)), [0, 0, 650, 200], labels)
        self.assertEqual([m["label"] for m in meta["marks"]], ["First", "Second", "Third", "Fourth"])

    def test_consent_required_before_dispatch_or_any_backend_read(self):
        local = Mock()
        good = dict(session="demo", preview=True, region=[2, 4, 200, 50], marks=True)
        for override in (dict(preview=False), dict(region=None), dict(marks=1), dict(preview="true"),
                         dict(region=[1, 2, 8, 7]), dict(region=[1, 2, 4001, 1000]),
                         dict(region=[True, 2, 12, 8]), dict(assess="Plan"), dict(assessments=["one"]),
                         dict(facts="ignored"), dict(verify_goal=True), dict(ocr=True),
                         dict(include_targets=True), dict(match="X")):
            with self.subTest(override=override), self.assertRaises(ValueError):
                skytools.invoke("skyuse_observe", dict(good, **override), local=local)
        with self.assertRaises(ValueError):
            validate_preview(dict(marks=True, region=good["region"]))
        self.assertEqual(local.mock_calls, [])

    def test_no_mixed_or_stale_response_at_the_adapter_boundary(self):
        opts = dict(session="demo", preview=True, region=[5, 6, 250, 80], marks=True, after_frame=2)
        data, meta = mark_preview(jpeg((250, 80)), opts["region"], [line("OK", [100, 26, 40, 16])])
        preview = dict(meta, region=opts["region"], frame=3, mimeType="image/jpeg")
        value = dict(stream=dict(foreground=True), preview=preview, _preview_jpeg=base64.b64encode(data).decode())
        mixed = dict(value, stream=dict(value["stream"], model_stream={"latest": "OTHER_CROP"}),
                     event={"zone": "OTHER_REGION"})
        reply = check_marked_reply(mixed, opts)
        self.assertNotIn("OTHER_CROP", str(reply))
        self.assertNotIn("OTHER_REGION", str(reply))
        for bad in (dict(preview=dict(preview, anchor="action")),
                    dict(preview=dict(preview, region=[1, 2, 250, 80])),
                    dict(preview=dict(preview, frame=2)), dict(stream=dict(foreground=False)),
                    dict(preview=dict(preview, marks=[dict(meta["marks"][0], box=[0, 1, 40, 16])])),
                    dict(preview=dict(preview, marks=[dict(meta["marks"][0], image_box=[0, 0, 30, 7])])),
                    dict(preview=dict(preview, marks=[dict(meta["marks"][0], number=2)])),
                    dict(timed_out=True), dict(error="Stop"), dict(verification={"matched": True}),
                    dict(_preview_jpeg=base64.b64encode(jpeg((251, 80))).decode()), dict(_preview_jpeg="xx")):
            with self.subTest(fields=bad.keys()), self.assertRaises(ValueError):
                check_marked_reply(dict(value, **bad), opts)
        check_marked_reply(dict(stream={}, timed_out=True), opts)
        with patch.object(skytools, "_invoke", return_value=value), self.assertRaises(ValueError):
            skytools.invoke("skyuse_observe", dict(opts, marks=False))


class ExportTests(unittest.TestCase):
    def inspect(self, data, fmt, *, portable=False, region=None):
        args = dict(session="fixture", match="example", ocr=True)
        if fmt is not None:
            args["export"] = fmt
        if region is not None:
            args["region"] = region
        server = Mock()
        result = dict(count=len(data), targets=data)
        if portable:
            result = dict(result, source="ocr", truncated=False)
        server.invoke.return_value = server.client.return_value = result
        with patch.object(skytools, "PORTABLE", portable):
            answer = skytools.invoke("skyuse_inspect", args, local=server)
        if portable:
            server.invoke.assert_called_once_with("skyuse_inspect", {k: v for k, v in args.items() if k != "export"})
        else:
            server.client.assert_called_once_with("fixture",
                dict(op="inspect", **{k: v for k, v in args.items() if k not in ("session", "export")}))
        return answer

    def test_return_only_selected_values_in_three_formats_both_backends(self):
        item = line('Öffnen, "read" | [go](file:demo) !<img>&', [110, 30, 42, 16], anchor="NEVER_EXPORT",
                    metadata="PRIVATE")
        for portable in (True, False):
            a = self.inspect([item], "json", portable=portable)
            exported = a["export"]
            self.assertEqual(exported["rows"], 1)
            self.assertFalse(exported["truncated"])
            self.assertEqual(exported["warning"], UNTRUSTED)
            self.assertEqual(json.loads(exported["text"]),
                             [dict(label=item["label"], role="text", x=110, y=30, width=42, height=16)])
            self.assertNotIn("NEVER_EXPORT", exported["text"])
            self.assertNotIn("PRIVATE", str(a))
            self.assertEqual(a["targets"][0]["anchor"], "NEVER_EXPORT")
            md = self.inspect([item], "markdown", portable=portable)["export"]["text"]
            self.assertEqual(len(md.splitlines()), 3)
            self.assertTrue(all(row.count("|") == 7 for row in md.splitlines()))
            self.assertIn("&#124;", md)
            for raw in ("<img>", "[go]", "file:", "NEVER_EXPORT"):
                self.assertNotIn(raw, md)
            data = self.inspect([item], "csv", portable=portable)["export"]["text"]
            self.assertEqual(list(csv.DictReader(StringIO(data)))[0]["label"], item["label"])

    def test_csv_quotes_and_neutralizes_formulas_in_both_text_columns(self):
        labels = ["=7+2", " +123", "-1", "@test", "\t=1", "\r\n=2", "\ufeff=3", "\u202e=4",
                  "\u200b -5", "＝1", "＋1", "－1", "＠A", '\n="x,y"\r\n+other']
        rows = [dict(label=s, role="\t=1", box=[10, 20, 32, 18]) for s in labels]
        data = self.inspect(rows, "csv")["export"]
        self.assertEqual(data["mimeType"], "text/csv")
        self.assertEqual(len(data["text"].splitlines()), len(labels) + 1)
        parsed = list(csv.DictReader(StringIO(data["text"])))
        self.assertEqual(len(parsed), len(labels))
        self.assertTrue(all(row["label"].startswith("'") and row["role"] == "'=1" for row in parsed))
        self.assertEqual(parsed[-1]["label"], "'=\"x,y\" +other")
        self.assertEqual(json.loads(self.inspect(rows, "json")["export"]["text"])[0]["label"], "=7+2")

    def test_bounded_filtered_page_and_empty_results(self):
        rows = [line(str(i), [50, 20, 45, 16]) for i in range(24)]
        value = self.inspect(rows, "json")
        self.assertEqual(value["export"]["rows"], 16)
        self.assertTrue(value["export"]["truncated"])
        self.assertEqual([x["label"] for x in json.loads(value["export"]["text"])],
                         [x["label"] for x in value["targets"]])
        data = self.inspect([line("CUT", [46, 20, 45, 18]), line("ONLY", [60, 28, 8, 8]),
                             line("SECRET", [60, 20, 20, 18], password=True)], "json",
                            region=[50, 20, 50, 18])
        self.assertEqual(data["export"]["rows"], 1)
        self.assertNotIn("CUT", str(data))
        self.assertNotIn("SECRET", str(data))
        for fmt, expected_lines in [("csv", 1), ("markdown", 2), ("json", 1)]:
            export = self.inspect([], fmt)["export"]
            self.assertEqual((export["rows"], export["truncated"]), (0, False))
            self.assertEqual(len(export["text"].splitlines()), expected_lines)

    def test_invalid_export_rejected_before_backend_no_change_to_default_inspection(self):
        server = Mock()
        for fmt in ("clipboard", "file", "CSV", 1, None):
            with self.assertRaises(ValueError):
                skytools.invoke("skyuse_inspect", dict(session="fixture", export=fmt), local=server)
        self.assertEqual(server.mock_calls, [])
        self.assertNotIn("export", self.inspect([line("OK", [10, 20, 52, 16])], None))
        with patch.object(skytools, "_invoke", return_value={"error": "Stopped"}):
            result = skytools.invoke("skyuse_inspect", dict(session="demo", export="csv"))
        self.assertEqual(result, {"error": "Stopped"})


@unittest.skipUnless(sys.platform == "win32", "Windows worker fixture")
class WindowsMarks(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, "path", [str(HOME / "test"), *sys.path]):
            from test_region_preview import REGION, RegionPreviewTests
        self.region = list(REGION)
        self.fixture = fx = RegionPreviewTests()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        self.addCleanup(fx.tearDown)
        self.desktop = fx.desktop
        self.rows = [line("Result", [82, 54, 35, 18])]
        native = self.desktop.native

        def marked(cmd, **kwargs):
            result = native(cmd, **kwargs)
            if cmd == "vision" and kwargs.get("marks") and self.rows is not None:
                result["mark_targets"] = self.rows
            return result
        self.desktop.engine.native = marked

    def test_one_capture_no_second_ocr_no_goal_or_new_anchor(self):
        task = self.desktop.engine.task
        task.anchors.last_preview = object()
        task.success = "Result"
        meta, content = self.fixture.observe(preview=True, marks=True, region=self.region, after_frame=2)
        self.assertNotIn("error", meta)
        self.assertEqual(self.desktop.captures, [dict(region=self.region, size=1024, marks=True)])
        self.assertNotIn("controls", self.desktop.calls)
        self.assertNotIn("ocr", self.desktop.calls)
        self.assertIn("forget", self.desktop.calls)
        self.assertEqual([x["type"] for x in content], ["text", "image"])
        self.assertNotEqual(content[-1]["data"], self.desktop.jpeg)
        self.assertIsNone(task.anchors.last_preview)
        self.assertFalse(task.completed)
        self.assertNotIn("verification", meta)
        self.assertNotIn("anchor", meta["preview"])
        self.assertEqual(meta["preview"]["marks"][0]["image_box"], [50, 30, 35, 18])

    def test_old_worker_interruption_and_stale_capture_return_neither_text_nor_pixels(self):
        args = dict(marks=True, region=self.region)
        self.rows = None
        self.fixture.denied(**args)
        self.rows = [line("NEVER", [82, 54, 35, 18])]
        self.desktop.after_capture = lambda: setattr(self.desktop, "foreground", False)
        self.fixture.denied(**args)
        self.desktop.foreground = True
        self.desktop.after_capture = lambda: setattr(self.desktop, "interrupted", True)
        self.fixture.denied(**args)
        self.assertEqual(self.desktop.calls.count("forget"), 3)
        self.desktop.interrupted = False
        self.desktop.after_capture = lambda: None
        self.desktop.engine.live.wait = Mock(return_value=dict(frame=4, change=.1))
        self.fixture.denied(after_frame=3, **args)
        self.desktop.engine.live.wait = Mock(return_value=None)
        meta, blocks = self.fixture.observe(preview=True, after_frame=3, **args)
        self.assertTrue(meta["timed_out"])
        self.assertNotIn("preview", meta)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(len(self.desktop.captures), 4)


class PortableMarks(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", [str(HOME / "scripts"), *sys.path]))
        from skyportable import Desktop
        from skydive_pipeline.anchors import Anchors
        d = self.desktop = Desktop()
        d.window = SimpleNamespace(token="window", xid=77, bounds=(5, 6, 1920, 1080))
        d.generation = 1
        self.current = d.window
        self.foreground = 77
        d.driver = SimpleNamespace(name="fixture", input=False, read_only=False,
                                   current=lambda w: self.current, foreground=lambda: self.foreground)
        d.task = SimpleNamespace(describe=lambda: {}, anchors=Anchors())
        d.guard = SimpleNamespace(cursor=None)
        self.crop = Mock(side_effect=lambda region: Image.new("RGB", region[2:], "#dfefff"))
        frame = SimpleNamespace(frame=11, at=1., crop=self.crop)
        newer = SimpleNamespace(frame=12, at=1., crop=Mock(side_effect=AssertionError("second capture")))
        d.dll = SimpleNamespace(closed=threading.Event(), reason="Stop", size=d.window.bounds[2:],
                                read=lambda *args, **kw: frame if args else newer)
        self.opts = dict(preview=True, region=[50, 36, 1280, 640], marks=True, after_frame=9)
        self.seen = []

        def recognize(image, region):
            self.seen.append((image.size, region))
            return [line("Check", [300, 186, 128, 40])]
        self.ocr = self.enterContext(patch("portable_targets.ocr", side_effect=recognize))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected process")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("Unexpected network")))

    def test_read_only_portal_and_desktop_use_exactly_one_original_crop(self):
        for read_only in (True, False):
            with self.subTest(read_only=read_only):
                self.desktop.driver.read_only = read_only
                self.seen.clear()
                self.crop.reset_mock()
                result = self.desktop.observe(self.opts)
                check_marked_reply(result, self.opts)
                self.crop.assert_called_once_with(tuple(self.opts["region"]))
                self.assertEqual(self.seen, [((1280, 640), tuple(self.opts["region"]))])
                self.assertEqual((result["preview"]["frame"], result["stream"]["frames"]), (11, 12))
                self.assertEqual(result["preview"]["marks"][0]["image_box"], [200, 120, 103, 32])
                self.assertNotIn("anchor", result["preview"])

    def test_no_capture_for_invalid_options_or_background(self):
        for extra in (dict(preview=False), dict(region=None), dict(verify_goal=True),
                      dict(region=[0, 0, 1920, 1080])):
            with self.assertRaises((ValueError, RuntimeError)):
                self.desktop.observe(dict(self.opts, **extra))
        self.foreground = 66
        with self.assertRaises((ValueError, RuntimeError)):
            self.desktop.observe(self.opts)
        self.crop.assert_not_called()
        self.ocr.assert_not_called()

    def test_focus_generation_or_session_loss_during_ocr_fails_closed(self):
        for event in ("focus", "move", "generation", "stop"):
            self.desktop.dll.closed.clear()
            self.current = self.desktop.window
            self.foreground = 77
            self.desktop.generation = 1

            def interrupt(*args):
                if event == "move":
                    self.current = SimpleNamespace(token="window", bounds=(5, 9, 1920, 1080))
                elif event == "focus":
                    self.foreground = 66
                elif event == "generation":
                    self.desktop.generation += 1
                else:
                    self.desktop.dll.closed.set()
                return [line("HIDDEN", [300, 186, 128, 40])]
            self.ocr.side_effect = interrupt
            with self.subTest(event=event), self.assertRaises((ValueError, RuntimeError)):
                self.desktop.observe(self.opts)


if __name__ == "__main__":
    unittest.main()
