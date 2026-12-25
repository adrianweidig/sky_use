"""No installed CLI, account, model, network or real screenshot is used."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from freefall.cli import _key_vendor, chatgpt_plan_check
from freefall.config import Config, ConfigError
from freefall.providers import Frame, Message, ProviderError, chatgpt, get_provider, spec_problem
from freefall.providers import xai


@pytest.mark.parametrize("spec", ["cursor:", "cursor:demo", "acp:demo"])
def test_unverifiable_agents_are_refused_before_lookup_or_launch(monkeypatch, spec):
    def unexpected(*args, **kwargs):
        pytest.fail("an unsupported agent was contacted")

    monkeypatch.setattr(subprocess, "Popen", unexpected)
    monkeypatch.setattr(chatgpt, "trusted_executable", unexpected)
    assert _key_vendor(spec) is None
    assert "disabled" in spec_problem(spec)
    with pytest.raises(ConfigError, match="ollama:"):
        get_provider(spec, Config())


@pytest.fixture
def discovery(tmp_path, monkeypatch):
    first, second = [str(tmp_path / d / "codex") for d in ("wrapper", "bundle")]
    monkeypatch.setattr(chatgpt, "ownership_issue", lambda: None)
    monkeypatch.setattr(chatgpt, "_candidate_dirs", lambda _: [str(Path(p).parent) for p in (first, second)])
    monkeypatch.setattr(chatgpt, "_safe_owner", lambda _: True)
    monkeypatch.setattr(chatgpt, "trusted_executable", lambda p: str(p) if str(p) in (first, second) else None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("FREEFALL_CODEX_BIN", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "unused-test-key")
    calls = []

    def version(argv, **kwargs):
        assert argv[1:] == ["--version"] and not kwargs.get("shell")
        assert kwargs["cwd"] == str(tmp_path)
        assert kwargs["stdin"] == kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        assert "OPENAI_API_KEY" not in kwargs["env"]
        assert 0 < kwargs["timeout"] <= 3
        calls.append(argv[0])
        return SimpleNamespace(returncode=1 if argv[0] == first else 0)

    monkeypatch.setattr(subprocess, "run", version)
    return first, second, calls


def test_codex_probe_is_lazy_and_selects_only_a_runnable_install(discovery, monkeypatch):
    first, second, calls = discovery
    cfg = Config(provider="chatgpt:")
    assert chatgpt.find_codex(cfg) == first
    provider = get_provider(cfg.provider, cfg)
    assert calls == []
    monkeypatch.setattr(chatgpt, "launch_argv", lambda path: [path, "app-server"])
    assert provider._launch() == [second, "app-server"]
    assert provider._launch() == [second, "app-server"]
    assert calls == [first, second]
    line, fix = chatgpt_plan_check(cfg, status=lambda p: "chatgpt" if p == second else pytest.fail("broken path"))
    assert second in line and fix is None


def test_codex_explicit_failure_never_falls_through(discovery, monkeypatch):
    first, second, calls = discovery
    cfg = Config(provider="codex:", codex_bin=first)
    assert chatgpt.find_codex(cfg, runnable=True) is None
    monkeypatch.setattr(chatgpt, "available_features", lambda *args: set())
    with pytest.raises(ProviderError, match="codex_bin"):
        get_provider(cfg.provider, cfg)._launch()
    result = SimpleNamespace(returncode=1, stdout="", stderr="missing executable")
    line, fix = chatgpt_plan_check(cfg, status=lambda p: chatgpt.login_status(p, run=lambda _: result))
    assert "unknown" in line and "codex_bin" in fix
    assert second not in calls


def test_codex_probe_is_bound_to_trust_and_timeout(discovery, monkeypatch):
    first, second, calls = discovery
    monkeypatch.setattr(chatgpt, "trusted_executable", lambda p: p if p == second else None)

    def timeout(argv, **kwargs):
        calls.append(argv[0])
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    assert chatgpt.find_codex(runnable=True) is None
    assert calls == [second]
    assert first not in calls


def test_mac_app_codex_candidate_is_available_only_on_mac(tmp_path, monkeypatch):
    folder = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin"
    monkeypatch.setattr(chatgpt.sys, "platform", "darwin")
    assert folder in chatgpt._candidate_dirs(tmp_path)
    monkeypatch.setattr(chatgpt.sys, "platform", "linux")
    assert folder not in chatgpt._candidate_dirs(tmp_path)


@pytest.fixture
def official_api(monkeypatch):
    for env in ("FREEFALL_XAI_BASE_URL", "FREEFALL_GROK_BASE_URL", "XAI_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "unused-test-key")
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            text='data: {"type":"response.output_text.delta","delta":"done"}\n\n'
                 'data: {"type":"response.completed","response":{"usage":{"input_tokens":42}}}\n\n',
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return requests


async def answer(provider, **kwargs):
    return "".join([p async for p in provider.stream([Message("user", "fixture")], **kwargs)])


@pytest.mark.parametrize("vendor", ["xai", "grok"])
def test_grok_uses_separate_api_billing_and_inline_images(official_api, monkeypatch, vendor):
    spec = f"{vendor}:vision-test"
    assert _key_vendor(spec) == "xai"
    with pytest.raises(ProviderError, match="XAI_API_KEY"):
        asyncio.run(answer(get_provider(spec)))
    assert not official_api
    monkeypatch.setenv("XAI_API_KEY", "mock-grok-api")
    provider = get_provider(spec)
    frame = Frame(b"fixture", 4, 3, 0)
    assert asyncio.run(answer(provider, images=[frame])) == "done"
    request, = official_api
    assert str(request.url) == "https://api.grok.com/v1/responses"
    assert request.headers["authorization"] == "Bearer mock-grok-api"
    payload = json.loads(request.content)
    assert payload["store"] is False and payload["model"] == "vision-test"
    assert "tools" not in payload and payload["input"][0]["content"][1]["image_url"] == frame.data_url()
    assert provider.timing.input_tokens == 42


def test_grok_rejects_other_credentials_targets_and_tools(official_api, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "mock-grok-api")
    cfg = Config()
    cfg.key_envs["xai"] = ["OPENAI_API_KEY"]
    with pytest.raises(ConfigError, match="XAI_API_KEY"):
        get_provider("grok:model", cfg)
    with pytest.raises(ProviderError, match="Tool requests"):
        asyncio.run(answer(get_provider("grok:model"), tools=[object()]))
    monkeypatch.setenv("FREEFALL_XAI_BASE_URL", xai.BASE_URL + "/different")
    with pytest.raises(ConfigError, match="official"):
        get_provider("xai:model")
    assert not official_api
