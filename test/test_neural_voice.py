"""Tiny synthetic voice packs, fake ONNX calls and silent device doubles only."""
import asyncio
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_voice as cli
from skydive_pipeline import local_speech_output as output, neural_catalog as catalog
from skydive_pipeline import neural_pack as pack, neural_speech as speech, speech_cache
from skydive_pipeline.live_voice import Voice

try:
    import numpy as np
except ImportError:
    np = None

NAME = "Supertonic 3 F5"
SETUP = ["--install-voices", "--accept-openrail"]


class VerifiedAssets(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows system provider")
    def test_native_digest_matches_reference_including_zero_bytes(self):
        blob = bytes(range(256)) * 4096 + b"\x00\x01\x00"
        self.assertEqual(pack._windows_sha256(blob), hashlib.sha256(blob).hexdigest())

    def test_only_large_native_windows_arm_assets_use_the_system_provider(self):
        data = bytes(range(256)) * 4096
        expected = hashlib.sha256(data).hexdigest()
        with patch.object(pack, "_windows_sha256", return_value=expected) as native:
            with patch("sysconfig.get_platform", return_value="win-amd64"):
                self.assertEqual(pack._asset_sha256(data), expected)
            with patch("sysconfig.get_platform", return_value="win-arm64"):
                self.assertEqual(pack._asset_sha256(data[:16]), hashlib.sha256(data[:16]).hexdigest())
                native.assert_not_called()
                self.assertEqual(pack._asset_sha256(data), expected)
                native.assert_called_once_with(data)

    def test_unavailable_provider_rechecks_bytes_but_a_digest_mismatch_is_final(self):
        data = b"\x00" * (1024 * 1024)
        expected = hashlib.sha256(data).hexdigest()
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        path = root / "fixture"
        path.write_bytes(data)
        with patch("sysconfig.get_platform", return_value="win-arm64"), patch.object(
            pack, "_windows_sha256", side_effect=OSError("unavailable")
        ) as native:
            self.assertEqual(pack._read(path, len(data), expected), data)
            with self.assertRaises(ValueError):
                pack._read(path, len(data), "0" * 64)
            native.side_effect = None
            native.return_value = "0" * 64
            with self.assertRaises(ValueError):
                pack._read(path, len(data), expected)


class Setup(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "pack"
        self.enterContext(patch.object(pack, "directory", return_value=self.root))
        self.enterContext(patch.object(pack, "find_spec", return_value=object()))
        self.client = MagicMock()
        self.enterContext(patch.dict(sys.modules, {"httpx": SimpleNamespace(Client=self.client)}))
        self.request = self.client.return_value.__enter__.return_value.stream
        self.response = self.request.return_value.__enter__.return_value
        self.response.status_code = 200
        self.data = b"neutral"
        self.response.iter_bytes.return_value = [self.data]
        self.fixture = {"onnx/fixture": (len(self.data), hashlib.sha256(self.data).hexdigest())}

    def test_pinned_inventory(self):
        self.assertEqual(len(pack.FILES), 17)
        self.assertEqual(sum(v[0] for v in pack.FILES.values()), 401291751)
        self.assertEqual({name.split("/")[1][:-5] for name in pack.FILES if name.startswith("voice_styles/")},
                         set(catalog.PRESETS))
        self.assertEqual(len({v[1] for v in pack.FILES.values()}), len(pack.FILES))
        self.assertEqual(catalog.alias(NAME), "Mira")
        self.assertEqual(catalog.alias("Supertonic 3 M5"), "Noah")
        self.assertEqual(len(set(catalog.PRESETS.values())), 10)
        self.assertIn(catalog.REVISION, catalog.LICENSE_URL)

    def test_cli_requires_explicit_separate_setup_and_no_network_on_list(self):
        self.enterContext(patch.object(cli, "inputs", return_value=[]))
        self.enterContext(patch.object(output, "_catalog", return_value=(None, [])))
        self.enterContext(patch.object(output, "_windows", return_value=[]))
        with redirect_stderr(StringIO()):
            for args in (SETUP[:1], SETUP[1:], SETUP + ["--lang", "de"], SETUP + ["--test-input"],
                         SETUP + ["--stdio"], SETUP + SETUP, ["--list", "--accept-openrail"]):
                with self.subTest(args=args), self.assertRaises(SystemExit):
                    cli.main(args)
        with redirect_stdout(StringIO()) as data:
            self.assertEqual(cli.main(["--list"]), 0)
        self.assertEqual(json.loads(data.getvalue()), {"voices": [], "inputs": []})
        for accept in (False, None, 1, "yes"):
            with self.assertRaises(ValueError):
                pack.install(accept_openrail=accept)
        self.client.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_setup_and_verified_reuse(self):
        with patch.object(pack, "FILES", self.fixture):
            with redirect_stdout(StringIO()) as data:
                self.assertEqual(cli.main(SETUP), 0)
            self.assertTrue(json.loads(data.getvalue())["ok"])
            self.request.assert_called_once_with("GET", f"{catalog.SOURCE}/resolve/{catalog.REVISION}/onnx/fixture")
            self.assertFalse(self.client.call_args.kwargs["trust_env"])
            self.assertEqual(self.client.call_args.kwargs["event_hooks"], {"request": [pack._before]})
            self.assertEqual((self.root / pack.MARKER).read_bytes(), pack.RECEIPT)
            self.assertEqual(len(pack.choices()), 10)
            self.assertTrue(pack.install(accept_openrail=True))
            self.assertEqual(self.request.call_count, 1)
            self.assertEqual(self.client.call_count, 1)
            with patch.object(pack, "find_spec", return_value=None):
                self.assertEqual(pack.choices(), [])
            (self.root / pack.MARKER).write_bytes(b"-" * len(pack.RECEIPT))
            self.assertFalse(pack.installed())

    def test_preflight_has_no_network_or_diagnostic_leaks(self):
        with patch.object(pack, "find_spec", return_value=None), redirect_stdout(StringIO()) as data:
            self.assertEqual(cli.main(SETUP), 1)
        self.assertEqual(json.loads(data.getvalue()), {"ok": False, "reason": "runtime"})
        self.assertFalse(self.root.exists())
        self.root.mkdir()
        (self.root / "unknown").write_bytes(b"client data")
        with patch.object(pack, "FILES", dict(self.fixture, unknown=(1, "abc"))), redirect_stdout(StringIO()) as data:
            self.assertEqual(cli.main(SETUP), 1)
        self.assertEqual(json.loads(data.getvalue()), {"ok": False, "reason": "conflict"})
        self.assertEqual((self.root / "unknown").read_bytes(), b"client data")
        self.client.assert_not_called()

    def test_oversize_short_corrupt_and_failed_download_never_enable(self):
        with patch.object(pack, "FILES", self.fixture):
            for chunks, status in (([self.data, b"x"], 200), ([b"x"], 200),
                                   ([b"Neutral"], 200), ([self.data], 404)):
                self.response.iter_bytes.return_value = chunks
                self.response.status_code = status
                with self.assertRaises(ValueError):
                    pack.install(accept_openrail=True)
                self.assertFalse((self.root / pack.MARKER).exists())
                self.assertFalse((self.root / "onnx/fixture").exists())

    def test_never_replace_local_data_or_accept_multiple_links(self):
        with patch.object(pack, "FILES", self.fixture):
            target = self.root / "onnx/fixture"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"Neutral")
            with self.assertRaises(ValueError):
                pack.install(accept_openrail=True)
            self.assertEqual(target.read_bytes(), b"Neutral")
            target.write_bytes(self.data)
            os.link(target, self.root / "duplicate")
            with self.assertRaises(ValueError):
                pack.install(accept_openrail=True)
            self.request.assert_not_called()
            self.assertFalse((self.root / pack.MARKER).exists())

    def test_redirect_closes_on_every_request_and_strips_credentials(self):
        url = SimpleNamespace(scheme="https", host="cas-bridge.xethub.hf.co", port=None, userinfo=b"")
        request = SimpleNamespace(url=url, headers=dict.fromkeys(
            ("authorization", "cookie", "proxy-authorization", "accept"), "fixture"))
        pack._before(request)
        self.assertEqual(request.headers, {"accept": "fixture"})
        for key, value in (("scheme", "http"), ("host", "huggingface.co.invalid"),
                           ("host", "fakehf.co"), ("port", 8443), ("userinfo", b"id")):
            with patch.object(url, key, value), self.assertRaises(ValueError):
                pack._before(request)


class Replies(unittest.IsolatedAsyncioTestCase):
    def test_curly_apostrophes_and_native_sentence_endings(self):
        table = range(65536)
        for code, text, expected in (("fr", "Je n’ai pas compris.", "Je n'ai pas compris."),
                                     ("it", "L’accesso", "L'accesso."),
                                     ("ja", "はい。", "はい。"),
                                     ("hi", "जी।", "जी।"),
                                     ("ar", "نعم؟", "نعم؟")):
            ids = speech._ids(table, text, code)
            self.assertEqual("".join(map(chr, ids)), f"<{code}>{expected}</{code}>")

    async def test_unavailable_explicit_voice_never_switches_backends(self):
        with patch.object(pack, "installed", return_value=False), patch.object(output, "_sapi") as win, \
                patch.object(output, "_unix") as unix, patch.object(speech_cache, "play") as play:
            self.assertFalse(await output.speak("Test.", Voice(name=NAME)))
            self.assertIsNone(await output.prepare_reply("Test.", Voice(name=NAME)))
            self.assertIsNone(await output.prepare_reply("Test.", Voice(name=NAME, language="zh")))
            for backend in win, unix, play:
                backend.assert_not_called()

    async def test_non_windows_prepared_reply_uses_original_sample_rate(self):
        reply = speech_cache.Reply(b"\x07\x00" * 800, rate=44100)
        with patch.object(output, "sys", SimpleNamespace(platform="linux")), \
                patch.object(speech, "render", return_value=reply) as render, \
                patch.object(speech_cache, "play", return_value=True) as play:
            ready = await output.prepare_reply("Test.", Voice(name=NAME))
            self.assertIs(ready, reply)
            self.assertTrue(await output.play_reply(ready))
            self.assertIs(play.call_args.args[0], reply)
            self.assertEqual(render.call_count, 1)

    async def test_cancellation_prevents_late_playback(self):
        started = asyncio.Event()
        loop = asyncio.get_running_loop()
        options = SimpleNamespace(terminate=False)

        def delayed(text, voice, ui, stop):
            stop.run_options = options
            loop.call_soon_threadsafe(started.set)
            stop.wait(2)
            return speech_cache.Reply(b"\x07\x00" * 800, rate=44100)

        with patch.object(speech, "render", side_effect=delayed), patch.object(speech_cache, "play") as play:
            task = asyncio.create_task(output.speak("Test.", Voice(name=NAME)))
            await asyncio.wait_for(started.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(options.terminate)
            play.assert_not_called()
            self.assertFalse(output._PLAYING.locked())


@unittest.skipIf(np is None, "Install the local speech extra for numerical checks")
class Synthesis(unittest.TestCase):
    def setUp(self):
        self.stop = output._SpeechStop()
        self.enterContext(patch.object(pack, "installed", return_value=True))
        self.enterContext(patch.object(pack, "directory", return_value=Path("fixture")))
        style = {"data": [1], "dims": [1, 1, 1]}
        params = json.dumps(dict(style_dp=style, style_ttl=style)).encode()
        self.enterContext(patch.object(pack, "asset", return_value=params))
        self.enterContext(patch.object(speech, "_index", return_value=list(range(1024))))
        self.graph = self.enterContext(patch.object(speech, "_graph"))
        for cache in (speech._duration, speech._decoder):
            cache.cache_clear()
            self.addCleanup(cache.cache_clear)
        self.enterContext(patch.dict(sys.modules, {"onnxruntime": SimpleNamespace(RunOptions=SimpleNamespace)}))

    def test_reject_unsupported_language_character_and_silent_audio(self):
        self.assertIsNone(speech.render("Test.", Voice(name=NAME, language="zh"), "en", self.stop))
        with self.assertRaises(ValueError):
            speech.render("Test 🎵", Voice(name=NAME), "de", self.stop)
        self.graph.assert_not_called()
        for bad in (np.zeros(44100), np.asarray([np.nan]), np.zeros(44100*25+1)):
            with self.assertRaises(ValueError):
                speech._shape(bad, 85)

    def test_aborted_graph_load_stops_before_inference(self):
        graph = Mock()
        self.graph.side_effect = lambda *args: self.stop.set() or graph
        with self.assertRaises(InterruptedError):
            speech.render("Test.", Voice(name=NAME), "de", self.stop)
        graph.run.assert_not_called()
        self.assertEqual(self.graph.call_count, 1)

    def test_finite_duration_required_before_larger_graphs(self):
        for seconds in (.01, 30, float("nan")):
            self.graph.return_value.run.return_value = [np.asarray([seconds])]
            self.assertIsNone(speech.render("Test.", Voice(name=NAME), "en", self.stop))
        self.graph.assert_called_once_with(Path("fixture"), "duration_predictor")
        self.assertEqual(self.graph.return_value.run.call_count, 3)

    def test_graph_failure_stops_the_cue_and_does_not_cache_a_partial_decoder(self):
        duration, unused = Mock(), Mock()
        duration.run.return_value = [np.asarray([1.05])]

        def verify(root, name):
            if name == "vector_estimator":
                raise ValueError("Voice asset verification failed")
            return duration if name == "duration_predictor" else unused

        self.graph.side_effect = verify
        with self.assertRaisesRegex(ValueError, "verification failed"):
            speech.render("Test.", Voice(name=NAME), "de", self.stop)
        self.assertEqual(speech._decoder.cache_info().currsize, 0)
        unused.run.assert_not_called()

    def test_internal_silence_survives_and_volume_is_bounded(self):
        raw = np.zeros(44100, dtype=np.float32)
        raw[11025:13025] = 2.
        raw[32000:34000] = -2.
        result = np.frombuffer(speech._shape(raw, 50), "<i2")
        self.assertLess(len(result), len(raw))
        self.assertLessEqual(max(abs(result)), 14100)
        self.assertEqual((result > 0).sum(), 2000)
        self.assertEqual((result < 0).sum(), 2000)
        self.assertEqual(np.count_nonzero(result[6000:16000]), 0)

    def test_graph_order_and_language_conditioning(self):
        graph = self.graph.return_value
        graph.run.side_effect = [[np.asarray([1.05])], [np.zeros(1)]] + [
            [np.zeros(1)] for _ in range(speech.STEPS)] + [[np.ones(44100, dtype=np.float32)]]
        reply = speech.render("Hör zu", Voice(name=NAME), "de", self.stop)
        self.assertEqual(reply.rate, 44100)
        self.assertEqual(len(reply.pcm), 88200)
        loads = [x.args[1] for x in self.graph.call_args_list]
        self.assertEqual(loads[0], "duration_predictor")
        self.assertCountEqual(loads[1:], ["text_encoder", "vector_estimator", "vocoder"])
        self.assertEqual(graph.run.call_count, 3 + speech.STEPS)
        self.assertIn("style_ttl", graph.run.call_args_list[1].args[1])
        self.assertIn("latent", graph.run.call_args_list[-1].args[1])
        text = graph.run.call_args_list[0].args[1]["text_ids"][0]
        self.assertEqual("".join(map(chr, text)), "<de>Ho\u0308r zu.</de>")
        self.assertTrue(all(call.args[-1] is self.stop.run_options for call in graph.run.call_args_list))
