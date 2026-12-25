"""Azure profiles use a concrete HTTPS resource, never an arbitrary URL."""

import pytest

from freefall.config import azure_resource_url, azure_deployment


@pytest.mark.parametrize("endpoint", [
    "https://demo.openai.azure.com:443/openai/v1/",
    "https://demo.services.ai.azure.com/",
    "https://example.cognitiveservices.azure.com",
])
def test_azure_resource_roots(endpoint):
    assert azure_resource_url(endpoint).endswith((".com", ":443"))


@pytest.mark.parametrize("endpoint", [
    "http://127.0.0.1:8080/", "https://example.invalid/", "https://demo.openai.azure.com:8001/",
    "https://demo.openai.azure.com/service/openai/v1", "https://demo.openai.azure.com/other",
    "https://demo.openai.azure.com/openai/v1?query", "https://demo.openai.azure.com#url",
    "https://example@demo.openai.azure.com",
])
def test_ambiguous_endpoint_fails_before_network(endpoint):
    with pytest.raises(ValueError):
        azure_resource_url(endpoint)


@pytest.mark.parametrize("deployment", ["../test", "example/1", "a" * 65, "name?", ""])
def test_deployments_are_names_only(deployment):
    with pytest.raises(ValueError):
        azure_deployment(deployment)


def test_azure_app_selection_includes_deployment_even_when_another_is_configured(tmp_path, monkeypatch):
    from freefall.config import load_config
    monkeypatch.setenv("FREEFALL_PROVIDER", "azure:previous")
    path = tmp_path / "custom.toml"
    path.write_text('provider = "azure:older"', encoding="utf-8")
    cfg = load_config(path, app_provider="azure:bound")
    assert cfg.provider == "azure:bound"
    assert "profile" in cfg.provider_note
    explicit = load_config(path, {"provider": "azure:direct"}, app_provider="azure:bound")
    assert explicit.provider == "azure:direct"
