"""Where the model runs. Both ways lead to the same Messages API, so nothing else has to know."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from anthropic import Anthropic, AnthropicFoundry, AsyncAnthropic, AsyncAnthropicFoundry
from azure.identity import DefaultAzureCredential, get_bearer_token_provider

FOUNDRY_SCOPE = "https://ai.azure.com/.default"
TIMEOUT_SECONDS = 120.0
RETRIES = 3


class Provider(StrEnum):
    FOUNDRY = "foundry"
    ANTHROPIC = "anthropic"


@dataclass(frozen=True, slots=True)
class ModelAccess:
    """Without a key, Foundry is entered with the identity the process runs under."""

    provider: Provider
    resource: str | None = None
    api_key: str | None = None
    base_url: str | None = None


def client(access: ModelAccess) -> Anthropic | AnthropicFoundry:
    if access.provider is Provider.ANTHROPIC:
        return Anthropic(api_key=access.api_key, base_url=access.base_url, timeout=TIMEOUT_SECONDS, max_retries=RETRIES)
    return AnthropicFoundry(
        resource=access.resource, api_key=access.api_key, azure_ad_token_provider=_entra_token(access),
        timeout=TIMEOUT_SECONDS, max_retries=RETRIES,
    )  # fmt: skip


def async_client(access: ModelAccess) -> AsyncAnthropic | AsyncAnthropicFoundry:
    if access.provider is Provider.ANTHROPIC:
        return AsyncAnthropic(
            api_key=access.api_key, base_url=access.base_url, timeout=TIMEOUT_SECONDS, max_retries=RETRIES
        )
    return AsyncAnthropicFoundry(
        resource=access.resource, api_key=access.api_key, azure_ad_token_provider=_entra_token(access),
        timeout=TIMEOUT_SECONDS, max_retries=RETRIES,
    )  # fmt: skip


def _entra_token(access: ModelAccess) -> Callable[[], str] | None:
    return None if access.api_key else get_bearer_token_provider(DefaultAzureCredential(), FOUNDRY_SCOPE)
