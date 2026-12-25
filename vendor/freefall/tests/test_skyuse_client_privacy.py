"""Synthetic model origins and private owner startup. No credentials, models or sockets."""

import asyncio
import json

import pytest

from freefall.config import Config
from freefall.safety import egress
from freefall.server.session import Session


@pytest.mark.parametrize("value,expected", [
    ("https://user:example@Render.Invalid:8443/path?q=example#part", "https://render.invalid:8443"),
    ("https://[2001:db8::1]:2048/path", "https://[2001:db8::1]:2048"),
    ("http://[::1]:8020/v1", "http://[::1]:8020"),
    ("http://localhost:8000", "http://localhost:8000"),
    ("http://127.0.0.1:1024/", "http://127.0.0.1:1024"),
    ("https://host.invalid/path", "https://host.invalid"),
])
def test_origin_only(value, expected):
    assert egress.sanitize_endpoint(value) == expected


@pytest.mark.parametrize("bad", [
    "http://[::1]suffix", "https://bad host", "https://bad\nhost", "http://x:70000", "http://x:0",
    "ws://localhost", "https:///no-host", "http://[::1", "https://127.0.0.1\\@remote.invalid",
    "https://a%40b.invalid", "https://x.invalid:", "https://a\tb", "http://[fe80::1%12]", "https://\u202e",
    "https://" + ("x" * 64) + ".invalid", "file:///test", "", None,
])
def test_unusable_origin_has_no_echo(bad):
    assert egress.sanitize_endpoint(bad) == "unknown"


@pytest.mark.parametrize("supported", [True, False])
def test_session_reports_sanitized_origins_only_when_negotiated(monkeypatch, tmp_path, supported):
    monkeypatch.setattr("freefall.server.session.WARM_VENDORS", ())
    monkeypatch.setenv("FREEFALL_VLLM_BASE_URL", "https://env.invalid:8443/path?example")
    cfg = Config(provider="ollama:sample", decider="structured:vllm:check", stt="openai-compatible:transcribe",
                 data_dir=str(tmp_path))
    cfg.base_urls.update({
        "ollama": "https://fixture.invalid:8123/private#fragment",
        "vllm": "https://overridden.invalid",
        "openai-compatible": "https://audio.invalid:9821/path",
    })

    class FakeSocket:
        sent = []

        async def send(self, raw):
            self.sent.append(json.loads(raw))

    async def run():
        s = Session(cfg, ws=FakeSocket())
        await s.create({"capabilities": ["disclosure.endpoints"] if supported else []})
        event = next(e["data"] for e in s.ws.sent if e["type"] == "session.created")
        await s.close()
        if supported:
            assert event["endpoints"] == {
                "provider": "https://fixture.invalid:8123",
                "decider": "https://env.invalid:8443",
                "stt": "https://audio.invalid:9821",
            }
        else:
            assert "endpoints" not in event
        assert not any(part in repr(event) for part in ("/private", "fragment", "/path", "overridden", "example"))

    asyncio.run(run())


def test_local_http_and_nemotron_origins_only(monkeypatch):
    cfg = Config(provider="fake", decider="http:http://127.0.0.1:8403/decision", stt="off")
    assert egress.self_hosted_endpoints(cfg) == {"decider": "http://127.0.0.1:8403"}
    cfg.decider = "http:https://invalid.invalid"
    assert egress.self_hosted_endpoints(cfg) == {"decider": "unknown"}
    monkeypatch.delenv("FREEFALL_NEMOTRON_BASE_URL", raising=False)
    cfg.decider = "nemotron"
    assert egress.self_hosted_endpoints(cfg) == {"decider": "http://127.0.0.1:8000"}
    cfg.decider = "local"
    cfg.stt = "openai-compatible:sample"
    assert egress.self_hosted_endpoints(cfg, voice_local=True) == {}
