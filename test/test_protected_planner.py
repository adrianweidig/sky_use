"""Synthetic files, listeners and model replies. No host model, desktop or credentials."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from skydive_pipeline import protected_planner as p, studio_bound_planner as b, wsl_chat
from skydive_pipeline.studio_local_endpoint import Target


BIND = "5" * 32


class Binding(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state = self.home / "state.json"
        self.key = self.home / "engine.key"
        self.state.write_text(json.dumps({"selected_model": p.CHAT.model, "desired": "on"}))
        self.key.write_text("test-only")
        self.paths = self.enterContext(patch.object(p, "_paths", return_value=(self.state, self.key)))
        self.relay = self.enterContext(patch.object(wsl_chat, "generation", return_value=BIND))

    def test_scan_never_opens_key_or_server(self):
        with patch.object(p, "_file", wraps=p._file) as read, patch("http.client.HTTPConnection") as remote:
            self.assertEqual(p.discover(), p.CHAT)
            read.assert_called_once_with(self.state, 65536)
            remote.assert_not_called()
        for value in ("{}", '[]', '{"desired":"off"}', '{"desired":"on","selected_model":"other"}',
                      '{"desired":"off","desired":"on","selected_model":"mistral-5-nano"}', " " * 65537):
            self.state.write_text(value)
            self.assertIsNone(p.discover())

    def test_rebind_and_lookalikes_cannot_fetch_key(self):
        approved = p.checked(p.CHAT, BIND)
        self.assertEqual(p.credentials(approved), "test-only")
        with patch.object(p, "_file", wraps=p._file) as read:
            self.relay.return_value = "7"*32
            for untrusted in (p.CHAT, approved, p.Checked("vllm", p.CHAT.url, p.CHAT.model, BIND)):
                with self.assertRaises(ValueError):
                    p.credentials(untrusted)
            self.assertNotIn(self.key, [call.args[0] for call in read.call_args_list])
            for bad in (Target("vllm", p.CHAT.url, "other"),
                        Target("vllm", "http://127.0.0.1:8001/v1", p.CHAT.model),
                        Target("omlx", p.CHAT.url, p.CHAT.model)):
                with self.assertRaises(ValueError):
                    p.checked(bad, self.relay.return_value)
        self.key.write_text("invalid\nheader")
        with self.assertRaises(ValueError):
            p.credentials(p.checked(p.CHAT, self.relay.return_value))

    def test_reject_shared_or_missing_key(self):
        self.key.unlink()
        self.assertIsNone(p.discover())
        try:
            os.link(self.state, self.key)
        except OSError:
            self.skipTest("Hard links unavailable.")
        self.assertIsNone(p.discover())

    def test_record_is_per_action_per_process_and_per_endpoint(self):
        target = p.checked(p.CHAT, BIND)
        args = ["live", "--provider", target.provider, "--decider", "local", b.OPTION, target.url]
        options = SimpleNamespace(studio_local_url=target.url, provider=target.provider, decider="local",
                                  allow_hosted=False, core_only=False, studio_live=True)
        with patch.dict(os.environ, {"HTTP_PROXY":"test", "VLLM_API_KEY":"test"}):
            env = b.job_environment(args, target)
        self.assertFalse({"HTTP_PROXY", "VLLM_API_KEY"} & env.keys())
        self.assertNotIn("test-only", env[b.MARKER])
        with patch.dict(os.environ, env):
            self.assertEqual(b.request_target(options), target)
            for record in ("", "[]", "false", '{"x":0}', "a"*600,
                           env[b.MARKER].replace("live", "pilot"), env[b.MARKER].replace(BIND, "0"*32),
                           env[b.MARKER].replace("local-wsl", "other"), env[b.MARKER] + " "):
                with patch.dict(os.environ, {b.MARKER: record}), self.assertRaises(ValueError):
                    b.request_target(options)
            with patch.dict(os.environ, {b.MARKER: b._identity("live", p.CHAT)}):
                self.assertIs(type(b.request_target(options)), Target)
            self.relay.return_value = "6"*32
            with self.assertRaises(ValueError):
                b.request_target(options)

    def test_normal_provider_stays_anonymous(self):
        with patch.object(p, "credentials", side_effect=AssertionError):
            cfg = b.local_config(p.CHAT, live=True)
            factory = Mock()
            self.assertIsNone(cfg.api_key("vllm"))
            b.build_brain(factory, cfg, cfg.provider, planning=True)
            factory.assert_called_once_with(cfg.provider, planning=True)

    def test_only_approved_factory_and_no_fallback(self):
        from freefall.server.session import NoModel
        target = p.checked(p.CHAT, BIND)
        cfg = b.local_config(target, live=False)
        self.assertIsNone(cfg.api_key("vllm"))
        self.assertFalse(cfg.fallback)
        factory, local = Mock(), NoModel()
        with patch.object(p, "adapter", return_value=object()) as adapter:
            b.build_brain(factory, cfg, cfg.provider, "local", planning=True)
            self.assertIs(factory.call_args.kwargs["model"], adapter.return_value)
            adapter.assert_called_once_with(target)
            b.build_brain(factory, cfg, model=local)
            self.assertIs(factory.call_args.kwargs["model"], local)
            for bad in ({"provider": "fake:demo"}, {"decider": "http"}, {"model": object()}):
                with self.assertRaises(ValueError):
                    b.build_brain(factory, cfg, **bad)
            self.relay.return_value = "7"*32
            with self.assertRaises(ValueError):
                b.build_brain(factory, cfg, cfg.provider)
            self.assertEqual(factory.call_count, 2)

    async def test_only_completed_card_checks_return_an_approval(self):
        with patch.object(p, "_catalog"), patch.object(p, "adapter") as adapter:
            for answers in ([False], [True, False], [True, True]):
                with patch.object(p, "_exercise", AsyncMock(side_effect=answers)) as test:
                    result = await p.probe()
                    self.assertIs(result["success"], all(answers))
                    self.assertIs("binding" in result, all(answers))
                    self.assertEqual(test.await_count, len(answers))
            adapter.side_effect = ValueError("private response")
            result = await p.probe()
            self.assertNotIn("private", str(result))
            self.assertFalse(result["success"])

    def test_catalog_accepts_only_the_exact_advertisement(self):
        approved = p.checked(p.CHAT, BIND)
        with patch("http.client.HTTPConnection") as transport:
            conn = transport.return_value
            response = conn.getresponse.return_value
            for status, payload in ((302, b""), (200, b"a" * 262145), (200, b'{"data":[{"id":"other"}]}'),
                                    (200, b'{"data":[],"data":[{"id":"mistral-5-nano"}]}')):
                response.status, response.read.return_value = status, payload
                with self.assertRaises(ValueError):
                    p._catalog(approved)
            response.read.return_value = b'{"data":[{"id":"mistral-5-nano"}]}'
            p._catalog(approved)
            transport.assert_called_with("127.0.0.1", 8000, timeout=5)
            conn.request.assert_called_with("GET", "/v1/models", headers={"Authorization":"Bearer test-only"})
            self.assertEqual(conn.request.call_count, 5)
            self.assertEqual(conn.close.call_count, 5)

    def test_unique_ipv4_listener(self):
        def row(host="127.0.0.1", port=8000):
            return struct.pack("<I4sIIII", 2, socket.inet_aton(host), socket.htons(port), 0, 0, 123)
        def table(*rows):
            return struct.pack("<I", len(rows)) + b"".join(rows)
        self.assertEqual(wsl_chat._owner(table(row(), row(port=8080))), 123)
        for packet in (table(), table(row("0.0.0.0")), table(row("127.0.0.2")),
                       table(row(), row()), table(row(), row("0.0.0.0")), table(row())[:-1]):
            with self.assertRaises(ValueError):
                wsl_chat._owner(packet)


if __name__ == "__main__":
    unittest.main()
