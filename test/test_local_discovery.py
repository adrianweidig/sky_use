"""Synthetic HTTP and process replies only. No service, WSL instance or model required."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import local_discovery as discovery
from skydive_pipeline.studio_local_endpoint import Target


def response(*rows):
    body = json.dumps({"data": list(rows)}).encode()
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body


class Peer:
    def __init__(self, replies):
        self.replies = replies
        self.address = self.request = None
        self.timeouts = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def settimeout(self, value):
        self.timeouts.append(value)

    def connect(self, address):
        self.address = address
        self.data = self.replies.get(address[1])
        if self.data is None:
            raise ConnectionRefusedError

    def sendall(self, raw):
        self.request = raw

    def recv(self, n):
        part, self.data = self.data[:n], self.data[n:]
        return part


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.replies, self.peers = {}, []
        self.enterContext(patch.dict(os.environ, {
            "SystemRoot": r"C:\Windows", "USERPROFILE": r"C:\Example",
            "HTTP_PROXY": "http://example.invalid", "OPENAI_API_KEY": "fixture",
            "FREEFALL_VLLM_BASE_URL": "https://example.invalid", "WSLENV": "fixture",
        }, clear=True))
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.enterContext(patch.object(discovery.socket, "socket", side_effect=self.socket))
        self.child = self.enterContext(patch.object(subprocess, "run", side_effect=self.status))
        self.ready = self.enterContext(patch.object(discovery.companion, "ready",
                                                    return_value={"enabled": True, "local_stt": True}))
        self.python = self.enterContext(patch.object(discovery.companion, "python_path",
                                                     return_value=r"C:\Example\runtime\python.exe"))
        self.decision = self.enterContext(patch.object(discovery.companion, "decision_status", return_value={
            "state": "ready", "capabilities": ["choice", "text"],
        }))

    def socket(self, family, kind):
        self.assertEqual((family, kind), (discovery.socket.AF_INET, discovery.socket.SOCK_STREAM))
        peer = Peer(self.replies)
        self.peers.append(peer)
        return peer

    def status(self, command, **options):
        self.assertIn(options["timeout"], (1.5, 4))
        self.assertIs(options["stdin"], subprocess.DEVNULL)
        self.assertIs(options["stderr"], subprocess.DEVNULL)
        self.assertIs(options["stdout"], subprocess.PIPE)
        self.assertTrue(options["check"])
        self.assertFalse(options.get("shell"))
        self.assertEqual(set(options["env"]), {"SystemRoot", "USERPROFILE"})
        if command[0].endswith("wsl.exe"):
            self.assertEqual(command, [r"C:\Windows\System32\wsl.exe", "--list", "--running", "--quiet"])
            data = "\ufeffUbuntu-24.04\r\nUbuntu-24.04\r\nExample\r\ninvalid/path\r\n".encode("utf-16-le")
        else:
            self.assertEqual(command, [r"C:\Example\runtime\python.exe", "-I", "-B", "-X", "utf8",
                                       "-m", "freefall", "speech-model", "status"])
            data = b"parakeet:v3 ready\nwhisper:small missing\nunknown ready\nwhisper:turbo ready\n"
        return subprocess.CompletedProcess(command, 0, stdout=data)

    def test_exact_origins_metadata_only_and_explicit_best_candidate(self):
        self.replies.update({
            8000: response({"id": "demo/vision", "owned_by": "vllm", "capabilities": ["vision", "tools"]},
                           {"id": "demo/vision"}, {"id": "local-chat"}),
            11434: response({"id": "qwen3-vl:4b-instruct"}),
            1234: response({"id": "example", "input_modalities": ["text", "image"]}),
        })
        result = discovery.discover()
        self.assertEqual(result.planners, (
            Target("vllm", "http://127.0.0.1:8000/v1", "demo/vision"),
            Target("lmstudio", "http://127.0.0.1:1234/v1", "example"),
            Target("ollama", "http://127.0.0.1:11434/v1", "qwen3-vl:4b-instruct"),
            Target("openai-compatible", "http://127.0.0.1:8000/v1", "local-chat"),
        ))
        self.assertEqual(result.recommended, result.planners[0])
        self.assertFalse(result.ambiguous)
        self.assertTrue(result.freefall and result.local_stt)
        self.assertEqual(result.speech_models, ("parakeet:v3", "whisper:turbo"))
        self.assertEqual(result.wsl, ("Ubuntu-24.04", "Example"))
        self.assertEqual(result.decision, {"state": "ready", "capabilities": ["choice", "text"]})
        self.assertNotIn("Ubuntu", repr(result))
        self.assertNotIn("demo/vision", repr(result))
        self.decision.assert_called_once_with()
        self.assertEqual(self.child.call_count, 2)
        self.assertCountEqual([p.address for p in self.peers], [("127.0.0.1", port) for port in (8000, 1234, 11434)])
        for peer in self.peers:
            self.assertTrue(peer.closed)
            self.assertTrue(all(0 < t <= .75 for t in peer.timeouts))
            self.assertEqual(peer.request, b"GET /v1/models HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                             b"Accept: application/json\r\nConnection: close\r\n\r\n" % peer.address[1])

    def test_tied_planners_require_selection_even_for_the_same_model_id(self):
        self.replies[8000] = response({"id": "test-vl", "owned_by": "oMLX"})
        self.replies[1234] = response({"id": "test-vl"}, {"id": "test-vl"})
        self.ready.return_value = None
        with patch.object(sys, "platform", "darwin"):
            result = discovery.discover()
        self.assertEqual([x.server for x in result.planners], ["lmstudio", "omlx"])
        self.assertTrue(result.ambiguous)
        self.assertIsNone(result.recommended)
        self.assertFalse(result.freefall or result.local_stt or result.wsl or result.speech_models)
        self.child.assert_not_called()
        self.python.assert_not_called()

    def test_rejects_nonplanners_private_ids_cloud_and_remote_routes(self):
        invalid = [None, 2, ["fake"], "sk-fixture", "hf_fixture", "cloud", "vision:cloud", "x-cloud",
                   "secret:fixture", "home/example", "../hidden", "https://example.invalid", "a" * 257,
                   "nemotron-decision", "Cloudflare/clef-flash", "sample-embedding", "reranker:latest",
                   "gemma3:1b-q4", "whisper:small", "text-embedding-3-small"]
        self.replies[8000] = response(
            *({"id": i} for i in invalid), None, {}, {"id": "app", "type": "embedding"},
            {"id": "vision-a", "input_modalities": ["text"]}, {"id": "vision-b", "capabilities": {"vision": False}},
            {"id": "remote", "remote_host": "https://example.invalid"})
        self.ready.side_effect = RuntimeError("unavailable")
        self.child.side_effect = FileNotFoundError
        self.decision.return_value = {"state": "expired"}
        result = discovery.discover()
        self.assertFalse(result.planners or result.ambiguous or result.recommended or result.freefall)
        self.assertEqual(result.decision, {"state": "expired"})
        self.assertEqual({t.model for t in result.decisions},
                         {"nemotron-decision", "Cloudflare/clef-flash", "gemma3:1b-q4", "vision-a", "vision-b"})
        self.assertEqual(result.decisions[0].model, "nemotron-decision")
        self.assertFalse(result.wsl)

    def test_no_redirects_auth_retry_or_use_of_broken_lists(self):
        for data in (
            b"HTTP/1.1 302 Found\r\nLocation: https://example.invalid\r\n\r\n",
            b"HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic\r\n\r\n",
            b'HTTP/1.1 200 OK\r\n\r\n{"data":[{"id":"a","id":"b"}]}',
            b'HTTP/1.1 200 OK\r\n\r\n{"error":1,"data":[{"id":"a"}]}',
            b"HTTP/1.1 200 OK\r\nContent-Length: 200\r\n\r\n{}",
            b"HTTP/1.1 200 OK\r\n\r\n" + b" " * 1_048_576,
            b"HTTP/1.1 200 OK\r\n\r\n\xff", b"malformed",
        ):
            self.replies[8000] = data
            count = len(self.peers)
            self.assertEqual(discovery._probe(8000), {})
            self.assertEqual(len(self.peers), count + 1)
            self.assertTrue(self.peers[-1].closed)

    def test_no_arbitrary_port_and_no_slow_drip(self):
        self.assertEqual(discovery._listing(9999), [])
        self.assertFalse(self.peers)
        self.replies[8000] = response({"id": "test-vision"})
        with patch.object(discovery, "monotonic", side_effect=[100., 101.]):
            self.assertEqual(discovery._probe(8000), {})
        self.assertTrue(self.peers[0].closed)

    def test_status_only_with_a_registered_runtime_and_a_local_system_root(self):
        self.ready.return_value = {"enabled": True, "local_stt": False}
        self.assertEqual(discovery._freefall(), (True, False, ()))
        with patch.dict(os.environ, {"SystemRoot": r"\\example\remote"}):
            self.assertEqual(discovery._wsl(), ())
        self.child.assert_not_called()
        self.ready.return_value["local_stt"] = True
        self.child.side_effect = None
        self.child.return_value = subprocess.CompletedProcess([], 0, stdout=b"needs-runtime\n")
        self.assertEqual(discovery._freefall(), (True, False, ()))
        self.child.side_effect = subprocess.TimeoutExpired("status", 4)
        self.assertEqual(discovery._freefall(), (True, True, ()))


if __name__ == "__main__":
    unittest.main()
