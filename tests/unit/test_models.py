from decimal import Decimal

import pytest
from anthropic.types import Usage

from customer_graph.models import connection
from customer_graph.models.connection import ModelAccess, Provider, async_client, client
from customer_graph.models.spend import ASSISTANT_MODEL, READER_MODEL, Spend, UnknownPrice, cost_of


def usage(**tokens: int) -> Usage:
    return Usage.model_validate({"input_tokens": 0, "output_tokens": 0} | tokens)


def test_reading_and_writing_the_cache_have_their_own_price():
    used = usage(
        input_tokens=1_000_000, output_tokens=100_000, cache_read_input_tokens=2_000_000,
        cache_creation_input_tokens=1_000_000,
    )  # fmt: skip
    # 1M at 4, 2M at 0.20, 1M at 4 and a quarter more, 0.1M at 20
    assert cost_of(ASSISTANT_MODEL, used) == Decimal("11.40")


def test_a_run_adds_up_exactly():
    spend = Spend()
    for _ in range(3):
        spend.add(READER_MODEL, usage(input_tokens=10, output_tokens=1, cache_read_input_tokens=5))
    assert (spend.calls, spend.input_tokens, spend.output_tokens) == (3, 45, 3)
    assert spend.usd == Decimal("0.00000465")


def test_a_model_without_a_price_cannot_have_a_budget():
    with pytest.raises(UnknownPrice, match="no price known for tomorrows-model; add it to"):
        cost_of("tomorrows-model", usage())


class SignedInProcess:
    def get_token(self, *scopes: str, **_: object):
        from azure.core.credentials import AccessToken

        return AccessToken(f"token for {scopes[0]}", 4_000_000_000)

    get_token_info = None


@pytest.mark.parametrize("connect", [client, async_client])
def test_foundry_is_entered_with_the_identity_of_the_process(monkeypatch, connect):
    monkeypatch.setattr(connection, "DefaultAzureCredential", SignedInProcess)
    monkeypatch.setattr(connection, "get_bearer_token_provider", lambda who, scope: lambda: who.get_token(scope).token)
    model = connect(ModelAccess(Provider.FOUNDRY, resource="customers"))
    assert str(model.base_url) == "https://customers.services.ai.azure.com/anthropic/"
    assert model.api_key is None
    assert model._azure_ad_token_provider() == "token for https://ai.azure.com/.default"


@pytest.mark.parametrize("connect", [client, async_client])
def test_with_a_key_nobody_signs_in(connect):
    assert connect(ModelAccess(Provider.FOUNDRY, resource="customers", api_key="k"))._azure_ad_token_provider is None
    model = connect(ModelAccess(Provider.ANTHROPIC, api_key="k", base_url="http://127.0.0.1:1"))
    assert (str(model.base_url).rstrip("/"), model.api_key) == ("http://127.0.0.1:1", "k")
