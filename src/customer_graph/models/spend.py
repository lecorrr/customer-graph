"""What the calls cost, so that a run can be stopped before it becomes expensive."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from anthropic.types import Usage


@dataclass(frozen=True, slots=True)
class Price:
    """US dollars for a million tokens. Writing to the cache costs a quarter more than reading input."""

    input: Decimal
    output: Decimal
    cached: Decimal


# What the settings use when they name no other. A name is what the provider's API calls the model.
ASSISTANT_MODEL = "claude-opus-5-5"
READER_MODEL = "claude-haiku-5-5"

# List prices of December 2026. Microsoft bills the same.
PRICES: Mapping[str, Price] = {
    "claude-opus-5-6": Price(Decimal(4), Decimal(20), Decimal("0.20")),
    ASSISTANT_MODEL: Price(Decimal(4), Decimal(20), Decimal("0.20")),
    "claude-sonnet-5-6": Price(Decimal(2), Decimal(10), Decimal("0.10")),
    READER_MODEL: Price(Decimal("0.10"), Decimal("0.50"), Decimal("0.01")),
}
MILLION = Decimal(1_000_000)


class UnknownPrice(ValueError):
    """A budget in dollars means nothing for a model whose price nobody entered."""


@dataclass(slots=True)
class Spend:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    usd: Decimal = Decimal(0)

    def add(self, model: str, usage: Usage) -> None:
        self.input_tokens += (
            usage.input_tokens + (usage.cache_read_input_tokens or 0) + (usage.cache_creation_input_tokens or 0)
        )
        self.output_tokens += usage.output_tokens
        self.calls += 1
        self.usd += cost_of(model, usage)


def cost_of(model: str, usage: Usage) -> Decimal:
    price = PRICES.get(model)
    if price is None:
        raise UnknownPrice(f"no price known for {model}; add it to models/spend.py")
    written = Decimal(usage.cache_creation_input_tokens or 0) * price.input * Decimal("1.25")
    read = Decimal(usage.cache_read_input_tokens or 0) * price.cached
    return (usage.input_tokens * price.input + written + read + usage.output_tokens * price.output) / MILLION
