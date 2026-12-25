"""Opt-in Grok Responses planner. API billing only, with no subscription login."""

from __future__ import annotations

from ..config import Config, ConfigError
from .base import ProviderError
from .openai_responses import OpenAIResponses

BASE_URL = "https://api.grok.com/v1"


class XAIResponses(OpenAIResponses):
    company = "Grok"
    key_env = "XAI_API_KEY"

    def __init__(self, model: str, *, api_key: str | None = None):
        super().__init__(model, api_key=api_key, base_url=BASE_URL)
        self.name = f"xai:{model}"

    async def stream(self, messages, *, images=(), tools=(), max_tokens=800):
        if tools:
            raise ProviderError("The Grok planner accepts text and images only. Tool requests are disabled.")
        if self.base_url != BASE_URL:
            raise ProviderError("The Grok planner requires its official Responses endpoint.")
        async for part in super().stream(messages, images=images, max_tokens=max_tokens):
            yield part


def create(model: str, config: Config) -> XAIResponses:
    # Never repurpose another vendor's key or send this one through a custom gateway.
    for vendor in ("xai", "grok"):
        if config.base_url_unchecked(vendor) not in ("", BASE_URL):
            raise ConfigError(f"Use the official Grok Responses endpoint {BASE_URL} for xai: and grok:.")
        names = config.key_envs.get(vendor, [])
        if (vendor == "xai" or names) and names != [XAIResponses.key_env]:
            raise ConfigError("The Grok planner requires XAI_API_KEY. Other key sources are disabled.")
    return XAIResponses(model, api_key=config.api_key("xai"))
