"""Compares what a finder saw with the text itself. What the text does not say is refused, whoever
claimed it: a model that made it up, a rule that matched too much, or a letter the OCR got wrong."""

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from customer_graph.core.facts_in_text import dates_in, ids_in, is_spelled_alike, numbers_in
from customer_graph.core.quotes import contains_quote, normalised
from customer_graph.documents import Passage
from customer_graph.reading.seen import SeenConcern, SeenPromise, SeenTerm

Value = str | int | Decimal | date | list[str]


@dataclass(slots=True)
class CheckedTerms:
    values: dict[str, Value] = field(default_factory=dict)
    # The passage each value was read in.
    passages: dict[str, int] = field(default_factory=dict)
    refused: list[str] = field(default_factory=list)


def text_of(passage: Passage) -> str:
    """What a finder reads and what quotes are looked up in."""
    return f"{passage.heading}\n{passage.text}" if passage.heading else passage.text


def is_quoted(passages: Iterable[Passage], number: int, quote: str) -> bool:
    return any(
        contains_quote(text_of(passage), quote, by_ocr=passage.confidence is not None)
        for passage in passages
        if passage.number == number
    )


def check_terms(title: str, passages: tuple[Passage, ...], seen: Iterable[SeenTerm]) -> CheckedTerms:
    checked = CheckedTerms()
    disputed = set()
    for term in seen:
        if not is_quoted(passages, term.passage, term.quote):
            checked.refused.append(f"{term.name}: the quote is not in passage {term.passage}")
            continue
        value = _VALUES[term.name](term.value.strip(), term.quote)
        if value is None:
            checked.refused.append(f"{term.name}: the quote does not support the value")
        elif checked.values.setdefault(term.name, value) != value:
            disputed.add(term.name)
        else:
            checked.passages.setdefault(term.name, term.passage)
    for name in disputed:
        # Two answers to one question: neither counts.
        del checked.values[name], checked.passages[name]
        checked.refused.append(f"{name}: more than one value")
    _compare_with_title(checked, title)
    return checked


def _compare_with_title(checked: CheckedTerms, title: str) -> None:
    """Files are named after their contract. That helps where the OCR lost the number, and where the
    two differ, the file may lie in the wrong place."""
    in_title = ids_in(title)
    found = checked.values.get("contract")
    if found is None and len(in_title) == 1:
        checked.values["contract"] = in_title.pop()
    elif found is not None and in_title and found not in in_title:
        del checked.values["contract"], checked.passages["contract"]
        checked.refused.append(f"contract: the text says {found}, the file is called '{title}'")


def is_supported_promise(passages: tuple[Passage, ...], promise: SeenPromise) -> bool:
    """The date has to be in the quote itself. The feature may be named elsewhere in the passage."""
    if not is_quoted(passages, promise.passage, promise.quote) or promise.due_on not in dates_in(promise.quote):
        return False
    text = next(text_of(passage) for passage in passages if passage.number == promise.passage)
    if promise.issue_key and promise.issue_key not in ids_in(text):
        return False
    return contains_quote(text, promise.feature, shortest=4)


def is_supported_concern(passages: tuple[Passage, ...], concern: SeenConcern) -> bool:
    return is_quoted(passages, concern.passage, concern.quote)


def _words(value: str, quote: str) -> str | None:
    return value if value and normalised(value) in normalised(quote) else None


def _id(value: str, quote: str) -> str | None:
    return value if value in ids_in(quote) else None


def _day(value: str, quote: str) -> date | None:
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    return day if day in dates_in(quote) else None


def _number(lowest: int, highest: int) -> Callable[[str, str], Decimal | None]:
    def read(value: str, quote: str) -> Decimal | None:
        try:
            number = Decimal(value)
        except InvalidOperation:
            return None
        if not number.is_finite():
            return None
        # "ninety (80) days" is an error in the contract or in the OCR, and nobody can tell which.
        fits = lowest <= number <= highest and number in numbers_in(quote) and is_spelled_alike(quote)
        return number if fits else None

    return read


def _whole(lowest: int, highest: int) -> Callable[[str, str], int | None]:
    read = _number(lowest, highest)

    def read_whole(value: str, quote: str) -> int | None:
        number = read(value, quote)
        return int(number) if number is not None and number == int(number) else None

    return read_whole


def _currency(value: str, quote: str) -> str | None:
    return value if re.fullmatch(r"[A-Z]{3}", value) and re.search(rf"\b{value}\b", quote) else None


def _products(value: str, quote: str) -> list[str] | None:
    names = [name.strip() for name in value.split(";") if name.strip()]
    return names if names and all(_words(name, quote) for name in names) else None


_VALUES: Mapping[str, Callable[[str, str], Value | None]] = {
    "contract": _id,
    "party": _words,
    "amendment": _whole(1, 99),
    "signed_on": _day,
    "starts_on": _day,
    "ends_on": _day,
    "notice_days": _whole(1, 365),
    "renewal_months": _whole(1, 120),
    "uplift_cap_pct": _number(0, 50),
    "p1_response_hours": _whole(1, 240),
    "annual_fee": _number(1, 1_000_000_000),
    "currency": _currency,
    "products": _products,
}
