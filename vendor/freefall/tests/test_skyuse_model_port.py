"""The local model path combines Freefall #1000, #1806, #1838, #2453 and PR 3031."""
import asyncio

import httpx
import pytest

from freefall import cli, first_model
from freefall.config import Config


def test_realtime_key_uses_dashscope_but_requires_selected_endpoint():
    from freefall.safety.egress import check

    spec = "qwen-realtime:example"
    assert cli._key_vendor(spec) == "dashscope"
    assert check("live provider", spec, Config(live_provider=spec)) == spec
    with pytest.raises(ValueError, match="not allowed"):
        check("live provider", spec, Config(live_provider="qwen-omni:unrelated"))


@pytest.mark.parametrize("avoid", [
    "gemma3:1b", "gemma3:270m", "someone/Gemma3:270M-it-qat", "gemma3:1b-Q4_0",
    "qwen3-vl:cloud", "qwen3-vl:235b-CLOUD", "vision-proxy/tiny-text:1b", None, 2,
])
def test_local_vision_skips_nonvisual_and_hosted_aliases(avoid):
    assert first_model.vision_model([avoid]) is None
    assert first_model.vision_model([avoid, "gemma3:4b"]) == "gemma3:4b"


def test_doctor_only_counts_models_with_a_usable_identifier():
    bad = [1, False, None, {}, {"id": 13}, {"id": " "}, {"model": "not an ID"}]
    def parse(data):
        return cli._local_server_status(httpx.Response(200, json={"data":data}), "local", ollama_model="gemma3:4b")
    assert cli._local_up([("ollama", parse(bad))]) == set()
    assert parse(bad + [{"id":"gemma3:4b "}]) == "reachable at local (1 models)"
    assert parse(bad + [{"id":"other"}]).endswith(cli.OLLAMA_MODEL_NOT_LISTED)


def test_keyless_compatible_server_and_separate_probe_deadlines(monkeypatch):
    cfg = Config(provider="openai-compatible:local-model")
    monkeypatch.setenv("FREEFALL_OPENAI_COMPATIBLE_BASE_URL", "http://127.0.0.1:49192/v1")
    monkeypatch.delenv("OPENAI_COMPATIBLE_API_KEY", raising=False)
    seen = []
    async def probe(req):
        seen.append((req.url.port, req.extensions["timeout"], req.headers.get("authorization")))
        if req.url.port == 49192:
            return httpx.Response(200, json={"data":[{"id":"local-model"}]})
        return httpx.Response(404)
    result = asyncio.run(cli._local_servers(cfg, httpx.MockTransport(probe)))
    assert cli._local_up(result) == {"openai-compatible"}
    assert cfg.provider in cli._ping_specs(cfg)
    assert len(seen) == 4 and all(t["read"] == 5 and t["connect"] == .5 for _, t, _ in seen)
    assert next(auth for p, _, auth in seen if p == 49192) is None
    fixes = []
    cli._model_fixes(fixes, set(), cli._local_up(result), cfg, (None, None))
    assert not fixes
    cli._model_fixes(fixes, set(), {"vllm"}, cfg, (None, None))
    assert any("no usable model" in f for f in fixes)


def test_doctor_does_not_add_a_hosted_compatible_gateway(monkeypatch):
    cfg = Config(provider="openai-compatible:remote")
    monkeypatch.setenv("FREEFALL_OPENAI_COMPATIBLE_BASE_URL", "https://example.invalid/v1")
    monkeypatch.delenv("OPENAI_COMPATIBLE_API_KEY", raising=False)
    attempts = []
    def probe(req):
        attempts.append(req.url.host)
        return httpx.Response(404)
    asyncio.run(cli._local_servers(cfg, httpx.MockTransport(probe)))
    assert "example.invalid" not in attempts
    assert cfg.provider not in cli._ping_specs(cfg)


def test_unknown_provider_setting_warns_without_showing_values(tmp_path, capsys, monkeypatch):
    from freefall.config import load_config

    monkeypatch.delenv("FREEFALL_PROVIDER", raising=False)
    sample = tmp_path / "test.toml"
    sample.write_text('planner = "example-test-value"\nprovider = "vllm:selected"\n', encoding="utf-8")
    assert load_config(sample).provider == "vllm:selected"
    warning = capsys.readouterr().err
    assert "provider" in warning and "example-test-value" not in warning
