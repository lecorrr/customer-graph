"""Messages about data from outside end in logs."""

import pytest
from pydantic import BaseModel, ValidationError

from customer_graph.core.validation import what_is_wrong


class Deal(BaseModel):
    amounts: list[int]


def test_what_does_not_fit_is_told_by_place_and_reason_without_the_value():
    with pytest.raises(ValidationError) as refused:
        Deal.model_validate({"amounts": ["1", *["349 thousand"] * 7]})
    said = what_is_wrong(refused.value)
    assert said.startswith("amounts.1: Input should be a valid integer")
    assert said.endswith("; and 2 more")
    assert "349" not in said
