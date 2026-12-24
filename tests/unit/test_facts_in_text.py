import calendar
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from customer_graph.core.facts_in_text import dates_in, ids_in, is_spelled_alike, numbers_in

DAYS = st.dates(date(2000, 1, 1), date(2099, 12, 31))
MONTH = "{:%B}"


@pytest.mark.parametrize(
    "form",
    [
        lambda d: d.isoformat(),
        lambda d: f"{d.day} {d:%B} {d.year}",
        lambda d: f"{d:%B} {d.day}, {d.year}",
        lambda d: f"{d:%b} {d.day}, {d.year}",
        lambda d: f"{d.day:02}.{d.month:02}.{d.year}",
        lambda d: f"{d.isoformat()}T09:30:00Z",
    ],
)
@given(day=DAYS)
def test_a_day_is_read_in_every_clear_form(form, day):
    text = f"The agreement ends on {form(day)} unless it is renewed."
    assert dates_in(text) == {day}
    assert numbers_in(text) - {Decimal(9), Decimal(30), Decimal(0)} == set(), "its digits are no numbers"


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("by the end of February 2028", date(2028, 2, 29)),
        ("by the end of February 2027", date(2027, 2, 28)),
        ("by the last day of Sept 2026", date(2026, 9, 30)),
        ("before the end of Q1 2027", date(2027, 3, 31)),
        ("on the 1st March 2027", date(2027, 3, 1)),
    ],
)
def test_the_end_of_a_period_is_its_last_day(text, day):
    assert dates_in(text) == {day}


@pytest.mark.parametrize("text", ["on 03/04/2027", "on 31 February 2027", "in March", "2027", "at 2027-13-01"])
def test_a_day_that_is_unclear_or_impossible_is_left_out(text):
    assert dates_in(text) == set()


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("a fee of 48,500 EUR", {48500}),
        ("a cap of 2.5 percent", {Decimal("2.5")}),
        ("EUR 1,250,000.50 a year", {Decimal("1250000.50")}),
        ("forty-five days", {45}),
        ("one hundred and twenty days", {120}),
        ("ninety (90) days", {90}),
        ("three cases and 4 defects", {3, 4}),
        ("P1", set()),
        ("case CS0020302 and issue POL-342", set()),
    ],
)
def test_numbers_are_read_in_digits_and_words(text, numbers):
    assert numbers_in(text) == {Decimal(number) for number in numbers}


@pytest.mark.parametrize("text", ["a fee of 147, 000 EUR", "a fee of 147 000 EUR", "a fee of 1,47,000"])
def test_a_number_that_was_torn_apart_is_left_out(text):
    """Read as 147 it would be wrong by a factor of a thousand."""
    assert Decimal(147) not in numbers_in(text)


@given(st.integers(0, 10**9))
def test_thousands_separators_change_nothing(number):
    assert numbers_in(f"It costs {number:,} EUR.") == numbers_in(f"It costs {number} EUR.") == {Decimal(number)}


def test_words_and_digits_that_disagree_are_noticed():
    assert is_spelled_alike("within ninety (90) days")
    assert not is_spelled_alike("within ninety (60) days")


def test_ids_of_records_are_found():
    text = "CS0020302 comes from POL-342; the contract is LM-2025-1103, tier 2, Q4 2026."
    assert ids_in(text) == {"CS0020302", "POL-342", "LM-2025-1103"}


def test_every_month_is_known():
    for number, name in enumerate(calendar.month_name):
        if name:
            assert dates_in(f"5 {name} 2027") == {date(2027, number, 5)}
