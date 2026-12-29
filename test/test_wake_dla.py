"""Policy, IPC and failure tests. No SDK, microphone, network or GPU needed."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import wake_dla as d, wake_models as models, wake_windows as windows

try:
    import numpy as np
except ImportError:
    np = None


class LocalCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "SkyUse"
        self.marker = self.home / d.MARKER
        self.marker.parent.mkdir(parents=True)
        self.record = dict(schema=1, enabled=True, revision=d.revision(), classifier_sha256=d.HEAD)
        self.marker.write_text(json.dumps(self.record), encoding="utf-8")
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.home.parent)))
        self.enterContext(patch.object(d, "_lane", None))


class Qualification(LocalCase):
    def test_exact_host_pack_and_revision(self):
        self.enterContext(patch.object(d.sys, "platform", "win32"))
        self.enterContext(patch.object(d.sys, "version_info", (3, 13)))
        self.enterContext(patch.object(d.platform, "machine", return_value="ARM64"))
        self.assertTrue(d.eligible(self.home))
        self.assertFalse(d.eligible(self.home.parent))
        for edit in (dict(enabled=1), dict(schema=True), dict(enabled=False),
                     dict(classifier_sha256="other"), dict(revision="outdated")):
            self.marker.write_text(json.dumps({**self.record, **edit}), encoding="utf-8")
            self.assertFalse(d.eligible(self.home))
        self.marker.unlink()
        self.assertFalse(d.eligible(self.home))

    def test_different_platform(self):
        for osname, arch, version in (("linux", "ARM64", (3, 13)), ("win32", "AMD64", (3, 13)),
                                      ("win32", "arm64", (3, 14))):
            with (patch.object(d.sys, "platform", osname), patch.object(d.sys, "version_info", version),
                  patch.object(d.platform, "machine", return_value=arch)):
                self.assertFalse(d.eligible(self.home))

    def test_no_optional_dependency_for_ineligible_calls(self):
        with patch.object(d, "Lane") as lane:
            spec = SimpleNamespace(ndim=2, shape=(25, 32))
            self.assertIsNone(d.preselect(self.home, "other", spec, None, None))
            self.assertIsNone(d.preselect(self.home, d.HEAD, SimpleNamespace(ndim=1), None, None))
            lane.assert_not_called()

    def test_invalid_encoder_is_never_rewritten(self):
        for buf in (b"", b"bad", bytes(1326578)):
            with self.assertRaises(ValueError):
                windows.contiguous(buf)

    def test_busy_or_unready_is_immediate_cpu(self):
        lane = d.Lane(self.home)
        self.assertIsNone(lane.try_encode(None))
        lane.ready.set()
        with lane.idle:
            self.assertIsNone(lane.try_encode(None))
        self.assertTrue(lane.jobs.empty())
        lane.close()
        self.assertFalse(lane.ready.is_set())
        self.assertTrue(lane.stopped.is_set())

    def test_unanswered_request_turns_off_worker(self):
        lane = d.Lane(self.home)
        lane.ready.set()
        lane.proc = Mock()
        lane.proc.poll.return_value = None
        self.assertIsNone(lane.try_encode(None))
        self.assertTrue(lane.stopped.is_set())
        lane.proc.terminate.assert_called_once()
        self.assertIsNone(lane.try_encode(None))

    def test_failed_worker_handshake_disables_acceleration(self):
        lane = d.Lane(self.home)
        proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b"bad"))
        with (patch.object(d.subprocess, "Popen", return_value=proc),
              patch.object(d.subprocess, "CREATE_NO_WINDOW", 0, create=True),
              patch.object(lane, "_preflight") as preflight):
            lane._serve(None)
            preflight.assert_not_called()
        self.assertTrue(lane.stopped.is_set() and not lane.ready.is_set())
        self.assertTrue(proc.stdin.closed and proc.stdout.closed)


@unittest.skipIf(np is None, "optional NumPy not available")
class Decisions(LocalCase):
    def setUp(self):
        super().setUp()
        self.spec = np.arange(452*32, dtype="f").reshape(452, 32)
        self.vectors = np.zeros((48, 96), "f")

    @staticmethod
    def score(batch):
        return batch[:, 0, :1]

    def test_negative_only_and_invalid_values(self):
        for value, expected in ((.01, 0.), (-.1, None), (1.1, None), (np.nan, None)):
            cpu = Mock()
            self.vectors[0, 0] = value
            self.assertEqual(d.decide(self.vectors, self.spec, cpu, self.score), expected)
            cpu.assert_not_called()

    def test_a_positive_npu_score_cannot_activate_a_negative(self):
        self.vectors[10, 0] = .999
        verified = np.zeros_like(self.vectors)
        cpu = Mock(side_effect=[verified[:16], verified])
        self.assertEqual(d.decide(self.vectors, self.spec, cpu, self.score), 0.)
        np.testing.assert_array_equal(cpu.call_args_list[0].args[0], self.spec[80:276])
        self.assertIs(cpu.call_args_list[1].args[0], self.spec)

    def test_hit_always_confirmed_with_fp32(self):
        self.vectors[32, 0] = .99
        confirmed = np.full((16, 96), .96, "f")
        cpu = Mock(return_value=confirmed)
        self.assertAlmostEqual(d.decide(self.vectors, self.spec, cpu, self.score), .96)
        np.testing.assert_array_equal(cpu.call_args.args[0], self.spec[-196:])
        self.assertEqual(cpu.call_count, 1)

    def test_guard_bands_return_to_unmodified_model(self):
        self.vectors[5, 0] = .70
        for value in (.499, .5, .501, .899, .90, .901, np.inf, np.nan, -1):
            cpu = Mock(return_value=np.full_like(self.vectors, value))
            self.assertIsNone(d.decide(self.vectors, self.spec, cpu, self.score))
        cpu = Mock(return_value=np.full_like(self.vectors, .73))
        self.assertAlmostEqual(d.decide(self.vectors, self.spec, cpu, self.score), .73)

    def test_diagnostic_score_and_errors_use_original(self):
        mel = lambda data: np.zeros((1, 452, 32), "f")
        encode = Mock(return_value=np.full_like(self.vectors, .88))
        row = dict(openwakeword=dict(sha256=d.HEAD))
        with (patch.object(models.sys, "platform", "win32"),
              patch.object(models, "asset", return_value=Path("test.onnx")),
              patch.object(models, "_wake_models", return_value=(mel, encode, self.score)),
              patch.object(models, "base", return_value=self.home / "voice-trials"),
              patch.object(d, "preselect", side_effect=ValueError) as attempt):
            self.assertAlmostEqual(models.open_wake_score(b"00", row), .88)
            attempt.assert_not_called()
            self.assertAlmostEqual(models.open_wake_score(b"00", row, for_vote=True), .88)
            attempt.assert_called_once()
        self.assertEqual(encode.call_count, 2)

    def test_removed_or_modified_marker_rejects_running_worker(self):
        for remove in (True, False):
            self.marker.write_text(json.dumps(self.record), encoding="utf-8")
            d._lane = d.Lane(self.home)
            if remove:
                self.marker.unlink()
            else:
                self.marker.write_text("{}", encoding="utf-8")
            with patch.object(d._lane, "try_encode") as encode:
                self.assertIsNone(d.preselect(self.home, d.HEAD, self.spec, None, None))
                encode.assert_not_called()
            self.assertTrue(d._lane.stopped.is_set())

    def test_shape_padding_and_stride(self):
        lane = d.Lane(self.home)
        for n in (24, 32, 48, 49, 64, 72):
            frames = 48 if n <= 48 else 72
            height = 76+8*(n-1)
            raw = np.arange(frames*96, dtype="f")
            lane.proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(raw.tobytes()))
            a = np.full((height, 32), 5, "f")
            value = lane._exchange(a)
            np.testing.assert_array_equal(value, raw.reshape(frames,96)[:n])
            packet = lane.proc.stdin.getvalue()
            self.assertEqual(packet[0], frames)
            self.assertEqual(packet[1:1+a.nbytes], a.tobytes())
            self.assertEqual(packet[1+a.nbytes:], bytes((frames-n)*8*32*4))

    def test_bad_reply_or_payload_does_not_count(self):
        lane = d.Lane(self.home)
        for raw in (b"", bytes(17), np.full((48,96), np.inf, "f").tobytes()):
            lane.proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(raw))
            with self.assertRaises((ValueError, OSError)):
                lane._exchange(self.spec)
        for bad in (self.spec.astype("d"), self.spec[:72], self.spec[:,:31],
                    np.full_like(self.spec, np.nan), np.zeros((645,32), "f")):
            with self.assertRaises(ValueError):
                lane._exchange(bad)

    def test_incomplete_windows_trimmed(self):
        d._lane = d.Lane(self.home)
        encode = Mock(return_value=np.zeros((72,96), "f"))
        with patch.object(d._lane, "try_encode", encode):
            for height in (644, 645, 647, 651):
                x = np.zeros((height, 32), "f")
                self.assertEqual(d.preselect(self.home, d.HEAD, x, None, self.score), 0.)
                self.assertEqual(encode.call_args.args[0].shape, (644,32))
            for height in (228-1, 652):
                self.assertIsNone(d.preselect(self.home, d.HEAD, np.zeros((height,32), "f"),
                                               None, self.score))
            self.assertEqual(encode.call_count, 4)

    def test_bad_or_slow_device_fails_preflight(self):
        lane = d.Lane(self.home)
        def original(batch):
            return np.zeros((len(batch), 96), "f")
        def cpu(_, spec):
            return np.zeros(((len(spec)-76)//8+1, 96), "f")
        with (patch.object(windows, "cpu", cpu),
              patch.object(lane, "_exchange", return_value=np.ones_like(self.vectors))):
            with self.assertRaisesRegex(ValueError, "quality"):
                lane._preflight(original)
        # Force equal times. Parity is insufficient to opt in.
        with (patch.object(windows, "cpu", cpu),
              patch.object(lane, "_exchange", return_value=self.vectors),
              patch.object(d.time, "perf_counter", side_effect=range(100))):
            with self.assertRaisesRegex(ValueError, "advantage"):
                lane._preflight(original)

    def test_untrusted_plan_never_deserialized(self):
        from skydive_pipeline import wake_dla_worker as worker
        trt = Mock()
        (self.home / "wake-48.plan").write_bytes(b"not an approved loadable")
        with self.assertRaisesRegex(ValueError, "unapproved plan"):
            worker.load_engine(trt, None, self.home, 48)
        trt.Runtime.assert_not_called()
        with self.assertRaisesRegex(ValueError, "unexpected size"):
            worker.load_engine(trt, None, self.home, 50)
        trt.Runtime.assert_not_called()

    def test_unknown_files_rejected_before_provider_import(self):
        from skydive_pipeline import wake_dla_worker as worker
        folder = self.marker.parent
        (folder / "tensorrt_lean").mkdir()
        (folder / "extra.dll").write_bytes(b"placeholder")
        with self.assertRaisesRegex(ValueError, "unexpected file"):
            worker.verify_pack(folder)

    def test_asset_failure_overrides_even_a_precomputed_vote(self):
        from concurrent.futures import Future
        entry = dict(sha256=d.HEAD, file="hey_jarvis_v0.1.onnx")
        failed = Future()
        failed.set_exception(ValueError("invalid_model"))
        with (patch.object(models.sys, "platform", "win32"),
              patch.object(models, "base", return_value=self.home / "voice-trials"),
              patch.object(d, "overlap", return_value=((None, None, None), failed)),
              patch.object(models, "_open_wake_value", return_value=.99)):
            with self.assertRaisesRegex(ValueError, "invalid_model"):
                models.open_wake_score(b"00", {"openwakeword": entry}, for_vote=True)

    def test_overlap_only_for_existing_qualified_binding(self):
        d._lane = d.Lane(self.home)
        lane = d._lane
        lane.models = (1, 2, 3)
        lane.verifier = Mock()
        item = dict(sha256=d.HEAD, file="hey_jarvis_v0.1.onnx")
        self.assertIsNone(d.overlap(self.home, item, None))
        lane.ready.set()
        for row in (dict(item, file="other.onnx"), dict(item, sha256="other")):
            self.assertIsNone(d.overlap(self.home, row, None))
        self.assertIsNone(d.overlap(self.home.parent, item, None))
        lane.verifier.submit.assert_not_called()
        self.assertIs(d.overlap(self.home, item, None)[0], lane.models)
        lane.verifier.submit.assert_called_once()

    def test_idle_ends_cleanly_without_a_retry_after_failure(self):
        lane = d.Lane(self.home)
        proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b"SKYDLA2\n" + (21).to_bytes(4, "little")))
        with (patch.object(d.subprocess, "Popen", return_value=proc),
              patch.object(d.subprocess, "CREATE_NO_WINDOW", 0, create=True),
              patch.object(d, "IDLE_SECONDS", .001), patch.object(lane, "_preflight")):
            lane._serve(None)
        self.assertTrue(lane.expired and lane.stopped.is_set() and not lane.ready.is_set())
        self.assertIsNone(lane.models)
        self.assertEqual(lane.pid, 21)


class HybridVotes(unittest.TestCase):
    def test_same_votes_as_exhaustive_rule(self):
        from itertools import product
        from skydive_pipeline import wake_decision as w, wake_audio, wake_reference
        voice = SimpleNamespace(word="Aurora")
        model = {"openwakeword": {}, "sherpa": (), "canary": {}}
        with (patch.object(models, "available", return_value=model),
              patch.object(models, "open_wake_score") as score,
              patch.object(models, "keyword") as keyword,
              patch.object(wake_audio, "short_name") as is_short,
              patch.object(models, "recognizer", return_value=None),
              patch.object(models, "supports_canary", return_value=True),
              patch.object(wake_reference, "matches") as matched):
            for short, acoustic, close, canary, ow, kw in product(
                    (False, True), (False, True), (False, True), (False, True), (0, 1, 2), (0, 1, 2)):
                is_short.return_value = short
                matched.return_value = canary
                score.return_value = [0., .5, .9][ow]
                keyword.side_effect = lambda *a, strict=False: kw == (2 if strict else 1)
                result = w._local_wake_only(b"synthetic", voice, ["aurora"] if close else [],
                                           acoustic, lambda status: None)
                strong = acoustic + canary + (ow == 2) + (kw == 2)
                weak = int(ow == 1) + (kw == 1)
                expected = strong >= 2 if short else bool(strong or weak >= 2 or (weak and close))
                self.assertEqual(result, expected, (short, acoustic, close, canary, ow, kw))

    def test_strict_check_survives_negative_and_skip_never_becomes_a_grant(self):
        from skydive_pipeline import wake_decision as w
        voice = SimpleNamespace(word="Aurora")
        model = {"openwakeword": {}, "sherpa": ()}
        with (patch.object(models, "available", return_value=model),
              patch.object(models, "open_wake_score", return_value=0.) as score,
              patch.object(models, "keyword", return_value=False) as keyword):
            self.assertFalse(w._local_wake_only(b"pcm", voice, [], False, lambda status: None))
            keyword.assert_called_once_with(b"pcm", model, strict=True)
            score.assert_called_once_with(b"pcm", model, for_vote=True)
            keyword.reset_mock()
            score.return_value = .95
            self.assertTrue(w._local_wake_only(b"pcm", voice, [], False, lambda status: None))
            keyword.assert_not_called()


class Probe(LocalCase):
    def test_missing_optional_runtime_never_imports_a_provider(self):
        from skydive_pipeline import npu
        with (patch("importlib.util.find_spec", return_value=None),
              patch("importlib.import_module") as load):
            result = npu.verify(None)
            self.assertFalse(result["npu_verified"])
            load.assert_not_called()

    def test_optional_runtime_is_used_only_by_the_explicit_graph(self):
        from skydive_pipeline import npu
        if np is None:
            self.skipTest("optional NumPy not available")
        from skydive_pipeline import npu_filter
        provider = Mock()
        with (patch("importlib.util.find_spec", return_value=object()),
              patch("importlib.import_module", return_value=provider) as load,
              patch.object(npu_filter, "compare_ort", return_value={"npu_verified": False}) as compare):
            self.assertFalse(npu.verify(None)["npu_verified"])
            load.assert_called_once_with("onnxruntime")
            provider.disable_telemetry_events.assert_called_once()
            compare.assert_called_once_with(provider, None)

    def test_isolated_wake_switch_never_opens_edge_graph(self):
        from skydive_pipeline import npu
        with (patch.object(npu, "wake_cli", return_value=0) as cli,
              patch.object(npu, "native_library") as native,
              patch.object(npu, "verify") as verify):
            self.assertEqual(npu.cli(["--wake", "--json"]), 0)
            cli.assert_called_once_with(True)
            native.assert_not_called()
            verify.assert_not_called()
            with patch.object(sys, "stderr", io.StringIO()), self.assertRaises(SystemExit):
                npu.cli(["--wake", "--verify"])

    def test_missing_profile_has_no_side_effect(self):
        from skydive_pipeline import npu
        with (patch.object(npu.sys, "platform", "linux"),
              patch.object(sys, "stdout", new_callable=io.StringIO) as stdout,
              patch("subprocess.run") as launch):
            self.assertEqual(npu.wake_cli(True), 1)
            report = json.loads(stdout.getvalue())
            self.assertFalse(report["npu_inference_verified"])
            self.assertEqual(report["status"], "wake_profile_unavailable")
            launch.assert_not_called()

    def test_no_marker_no_worker_or_audio(self):
        from skydive_pipeline import wake_dla_check as probe
        with (patch.object(d, "eligible", return_value=False), patch.object(probe, "run") as run,
              patch.object(sys, "stdout", new_callable=io.StringIO) as stdout):
            self.assertEqual(probe.cli(["--json"]), 1)
            self.assertFalse(json.loads(stdout.getvalue())["npu_inference_verified"])
            run.assert_not_called()

    def test_no_user_data_in_probe_error(self):
        from skydive_pipeline import wake_dla_check as probe
        with (patch.object(d, "eligible", return_value=True),
              patch.object(probe, "run", side_effect=ValueError("private path")),
              patch.object(sys, "stdout", new_callable=io.StringIO) as stdout):
            self.assertEqual(probe.cli(["--json"]), 1)
            self.assertNotIn("private", stdout.getvalue())
            self.assertEqual(json.loads(stdout.getvalue())["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
