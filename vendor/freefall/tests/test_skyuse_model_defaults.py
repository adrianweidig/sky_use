"""The install does not assume a second model, a credential or a cloud provider."""
import asyncio

import httpx
import pytest

from freefall import config
from freefall.decide import get_decider
from freefall.decide.base import MalformedDecision
from freefall.decide.ollama import _extract_logprobs
from test_ollama_decider import QUESTIONS, server


def test_key_alone_never_selects_a_second_model(monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATHS", [])
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.delenv("FREEFALL_DECIDER", raising=False)
    assert config.Config().decider == config.load_config().decider == "local"
    monkeypatch.setenv("FREEFALL_DECIDER", "ollama:small")
    assert config.load_config().decider == "ollama:small"


@pytest.mark.parametrize("value", [1.01, 10**400, True, float("inf")])
def test_bad_token_probability_fails_closed(value):
    with pytest.raises(MalformedDecision):
        _extract_logprobs({"logprobs": [{"token": "A", "logprob": value}]})


def test_local_checker_cannot_redirect_to_a_different_host(monkeypatch):
    seen = []
    decider = get_decider("ollama:tiny", config.Config())
    response = httpx.Response(307, headers={"location": "https://example.invalid/elsewhere"})
    with server(response, seen), pytest.raises(MalformedDecision):
        asyncio.run(decider.decide([QUESTIONS[2]], text="Test"))
    assert len(seen) == 1
    assert seen[0].url.host == "localhost"


def test_invalid_ollama_address_has_no_implicit_egress():
    with pytest.raises(config.ConfigError):
        get_decider("ollama:tiny", config.Config(base_urls={"ollama": "https://model.invalid/api?token=q"}))
