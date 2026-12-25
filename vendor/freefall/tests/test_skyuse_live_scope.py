"""Verify local Live routing and explicit backup planner opt-in with inert fixtures."""
import asyncio

import pytest

from freefall import cli, live
from freefall.config import Config
from freefall.safety import egress
from freefall.server.session import LiveStartError, Session

SPEC = "local-realtime:example"


def local_config(**changes):
    values = dict(provider="fake:test", decider="local", live_provider=SPEC, stt="off",
                  base_urls={"local-realtime": "http://127.0.0.1:1234/v1"}, grounder="")
    return Config(**(values | changes))


@pytest.mark.parametrize("changes", [
    {"provider": "openai:example"}, {"decider": "openai:example"},
    {"grounder": "anthropic:example"}, {"stt": "openai:example"},
    {"allowed_providers": ["openrouter:example"]}, {"fallback": ["openai:example"]},
    {"allowed_deciders": ["structured:ollama:example-cloud"]},
    {"base_urls": {"local-realtime": "https://example.invalid/v1"}},
    {"base_urls": {}}, {"live_provider": "local-realtime:another"},
    {"pointer": "dexter:ws://example.invalid:8000/ws"},
])
def test_local_session_rejects_hosted_helpers_or_rebinding_before_backend(monkeypatch, changes):
    cfg = local_config(**changes)
    monkeypatch.setattr(live, "make_backend", lambda *a, **k: pytest.fail("unexpected model connection"))
    s = Session(cfg)
    s.owner = True
    with pytest.raises(LiveStartError):
        asyncio.run(s.live_start(provider=SPEC))
    assert s.live is None


def test_local_route_names_one_service_and_needs_no_key():
    cfg = local_config()
    assert cli._key_vendor(SPEC) is None
    assert egress.is_local("live provider", SPEC, cfg)
    assert not egress.is_local("provider", SPEC, cfg)
    egress.require_local_realtime(SPEC, cfg)


def test_wire_client_does_not_inherit_alternates_without_support(monkeypatch):
    cfg = local_config(fallback=["anthropic:backup"])
    s = Session(cfg, ws=object())
    marker = object()
    monkeypatch.setattr(s, "fallback_providers", lambda spec: [marker])
    assert not egress.screen_stays_local(cfg)
    assert not s.brain(planning=True).fallback_providers
    s.capabilities.add("planner.fallback")
    assert s.brain(planning=True).fallback_providers == [marker]
    assert not s.brain(planning=True, provider="fake:test").fallback_providers
