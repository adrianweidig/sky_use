"""Use the optional Freefall Guide with a scripted provider and a synthetic JPEG."""
import asyncio
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).absolute().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src"), str(ROOT / "test")]
from skydive_pipeline import companion_guide as guide, companion_overlay as overlay, companion_live as mod
from test_companion_live import Fixture, options
from PIL import Image


IMAGE_REQUEST = "Point to the left half of this image."


class Geometry(unittest.TestCase):
    def test_pixel_centres_and_odd_crop(self):
        frame, box = SimpleNamespace(width=10, height=10), [50, 25, 201, 111]
        self.assertEqual(guide.project(frame, box, 0, 0), (60, 30))
        self.assertEqual(guide.project(frame, box, 9, 9), (240, 130))
        for x, y in ((-1, 0), (10, 0), (True, 0), (1, 10), (1.0, 2)):
            with self.assertRaisesRegex(mod.Halt, "guide_outside_crop"):
                guide.project(frame, box, x, y)

    def test_pointer_and_legacy_marks(self):
        frame, box = SimpleNamespace(width=360, height=200), [10, 20, 360, 200]
        for verb, args, point in (
            ("point_at", dict(x=5, y=8), (15, 28)),
            ("arrow", dict(x1=51, y1=74, x2=5, y2=8), (15, 28)),
            ("circle", dict(x=5, y=8, r=12), (15, 28)),
            ("highlight", dict(x=5, y=8, w=8, h=10), (18, 32)),
            ("highlight", dict(x=5, y=8, w=4, h=161), (16, 108)),
        ):
            actual, shape = guide.marker(frame, box, verb, args)
            self.assertEqual(actual, point)
            if shape:
                x, y, image = overlay.outline(shape, 192)
                self.assertGreaterEqual(x, box[0])
                self.assertGreaterEqual(y, box[1])
                self.assertTrue(image.getbbox())
        with self.assertRaisesRegex(mod.Halt, "unsupported_guide_command"):
            guide.marker(frame, box, "click", dict(x=5, y=8))

    def test_model_reply_card_is_not_cached(self):
        first = overlay.caption("Plain text " * 22, "de", 144)
        other = overlay.caption("Different answer", "de", 144)
        self.assertNotEqual(first.tobytes(), other.tobytes())
        self.assertEqual(first.size, (540, 153))
        self.assertFalse(hasattr(overlay.caption, "cache_info"))


def jpeg(color):
    data = BytesIO()
    Image.new("RGB", (180, 100), color).save(data, format="JPEG")
    return base64.b64encode(data.getvalue()).decode()


class Camera(Fixture):
    def __init__(self):
        super().__init__()
        self.counter = 0
        self.picture = jpeg("#37415c")

    def invoke(self, name, **args):
        if name == "skyuse_observe":
            assert args["session"] == self.token and args["region"] == self.region and args["preview"]
            self.counter += 1
            return dict(stream=self.state, _preview_jpeg=self.picture,
                        preview=dict(anchor="%016x" % self.counter, frame=self.counter, width=180, height=100,
                                     mimeType="image/jpeg", region=self.region))
        return super().invoke(name, **args)


class Brain(unittest.IsolatedAsyncioTestCase):
    async def test_real_continuous_advice_pipeline_crops_successive_frames(self):
        from portable_stream import Feed
        from skydive_pipeline.config import Endpoint, LiveSchedule
        from skydive_pipeline.decision import STATES
        d = Camera()
        d.dll = Feed(d.state["generation"], (500, 300))
        d.io = SimpleNamespace(foreground=lambda: 11)
        d.frames = lambda rect, size: d.dll.sky_stream_view(d.state["generation"], rect, size)
        ep = Endpoint(model="Cloudflare/clef-flash", url="http://127.0.0.1:8111")
        settings = SimpleNamespace(decision=ep, decision_mode="model", min_confidence=.65, min_margin=.15,
                                   live=LiveSchedule(parallel=8))
        seen, levels = [], []
        def fake(endpoint, path, payload):
            self.assertEqual(endpoint, ep)
            self.assertEqual(path, "/v1/systemone")
            jpeg = base64.b64decode(payload["images"][0].split(",", 1)[1], validate=True)
            with Image.open(BytesIO(jpeg)) as image:
                seen.append((image.size, image.getpixel((50, 50))))
            answer = "WAIT" if len(seen) == 1 else "ACT"
            return dict(answers=dict(state=dict(choice=answer, probabilities={s: float(s == answer) for s in STATES})))
        def push(color):
            plane = Image.new("RGB", (500, 300), "black")
            plane.paste(color, (10, 20, 370, 220))
            d.dll.push(plane.tobytes("raw", "BGRX"))
        def emit(row):
            if row["status"] == "ready" and not row.get("advice"):
                push("red")
            if row.get("advice") == "WAIT" and not levels:
                levels.append(live.watcher.report()["requests"]["parallel"])
                push("lime")
            if row.get("advice") == "ACT":
                live.inbox.submit("stop")
        opts = options("--watch", "Ready?", "--apply")
        with patch("skydive_pipeline.config.Settings.load", return_value=settings), \
                patch("skydive_pipeline.decision.post", side_effect=fake), patch.object(overlay, "Overlay"), \
                patch.object(mod, "sys", SimpleNamespace(platform="linux")):
            cfg, watch = mod.prepare(opts)
            live = mod.Live(d, opts, d.target, emit, config=cfg, watch=watch)
            result = await live.run()
        self.assertEqual(result["reason"], "user_stop")
        self.assertEqual(levels, [8])
        self.assertEqual([size for size, _ in seen], [(360, 200)] * 2)
        self.assertGreater(seen[0][1][0], 240)
        self.assertGreater(seen[1][1][1], 240)
        self.assertFalse(d.applied or result["verified"])
        self.assertFalse(live.watcher.worker.is_alive())

    async def test_local_grounding_discards_old_result_and_never_acts(self):
        from skydive_pipeline.config import Endpoint
        ep = Endpoint(model="eschatialabs/Deixis-4B", url="http://127.0.0.1:8111")
        d, replies, markers = Camera(), [], []
        def fake(endpoint, path, payload):
            self.assertEqual(endpoint.url, ep.url)
            self.assertEqual(path, "/v1/chat/completions")
            image = payload["messages"][0]["content"][0]["image_url"]["url"]
            self.assertEqual(image, "data:image/jpeg;base64," + d.picture)
            replies.append(path)
            if len(replies) == 1:
                # Simulate a change outside the downsampled motion grid.
                d.picture = jpeg("#44684a")
                box = [0, 0, 100, 100]
            else:
                box = [250, 250, 750, 750]
            return dict(choices=[dict(message=dict(content=json.dumps(dict(box=box))))])
        def emit(row):
            if row["status"] == "found":
                markers.append(live.point)
                live.inbox.submit("stop")
        opts = options("--ground", "Test shape", "--apply")
        with patch("skydive_pipeline.config.Settings.load", return_value=SimpleNamespace(grounding=ep)), \
                patch("skydive_pipeline.visual.post", side_effect=fake), patch.object(overlay, "Overlay"):
            live = mod.Live(d, opts, d.target, emit)
            result = await live.run()
        self.assertEqual(result["reason"], "user_stop")
        self.assertEqual(len(replies), 2)
        self.assertEqual(markers, [(190, 120)])
        self.assertEqual((result["applied"], result["verified"]), (0, False))
        self.assertNotIn("skyuse_run", d.calls)

    async def test_missing_grounding_cannot_start_capture(self):
        d = Camera()
        with patch("skydive_pipeline.config.Settings.load", return_value=SimpleNamespace(grounding=None)):
            result = await mod.Live(d, options("--ground", "Test shape"), d.target, Mock()).run()
        self.assertEqual(result["reason"], "local_grounding_required")
        self.assertEqual(d.calls, [])

    async def test_real_guide_session_and_followup_without_input(self):
        try:
            from freefall import config
            from freefall.providers.fake import FakeProvider
            from freefall.server import session
        except ModuleNotFoundError as e:
            self.skipTest("Optional Freefall dependencies not installed: " + e.name)
        d = Camera()
        hud = Mock()
        opts = options("--provider", "ollama:example", "--text", IMAGE_REQUEST)
        opts.core_only = False
        events = []
        def emit(row):
            events.append(row)
            if row["status"] == "guided":
                if row["requests"] == 1:
                    live.inbox.submit("ask", "What did you mean?")
                else:
                    live.inbox.submit("stop")
        model = FakeProvider(script=['say "Private answer"\npoint 25 40\n'
                                     'highlight 15 30 20 15\ndone "shown"\n',
                                     'arrow 15 30 25 40\ncircle 25 40 7\ndone "done"\n'])
        with tempfile.TemporaryDirectory() as home, \
                patch.dict(os.environ, {"HOME": home, "USERPROFILE": home, "XDG_CONFIG_HOME": home,
                                        "LOCALAPPDATA": home, "XDG_STATE_HOME": home, "FREEFALL_OWNER_TOKEN": ""}), \
                patch.object(config, "load_config", side_effect=lambda overrides: config.Config(
                    **overrides, data_dir=home, runs_dir=home)), \
                patch("socket.create_connection", side_effect=AssertionError), \
                patch.object(overlay, "Overlay", return_value=hud), \
                patch.object(session, "get_provider", return_value=model):
            cfg, _ = mod.prepare(opts)
            self.assertIsNotNone(cfg, "The visual request must select the Guide provider")
            live = mod.Live(d, opts, d.target, emit, config=cfg)
            result = await asyncio.wait_for(live.run(), 5)
        self.assertEqual(result["reason"], "user_stop", events)
        self.assertEqual((result["requests"], result["applied"]), (2, 0))
        self.assertEqual(d.calls.count("skyuse_start"), 1)
        self.assertNotIn("skyuse_run", d.calls)
        self.assertGreaterEqual(d.counter, 4)
        self.assertFalse(live.history)
        self.assertEqual([call["images"] for call in model.calls], [1, 1])
        self.assertIn(IMAGE_REQUEST, str(model.calls[1]["messages"]))
        self.assertTrue(any("Private answer" == item.args[5] for item in hud.update.call_args_list))
        marks = [item.args[4][0] for item in hud.update.call_args_list if item.args[4]]
        for name in ("arrow", "highlight", "circle"):
            self.assertIn(name, marks)
        self.assertNotIn("Private answer", json.dumps(events))
        self.assertNotIn(IMAGE_REQUEST, json.dumps(events))


if __name__ == "__main__":
    unittest.main()
