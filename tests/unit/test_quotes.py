import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from customer_graph.core.quotes import contains_quote

TEXT = (
    "Either party may terminate this Agreement by giving ninety (90) days’ written notice before the end of the "
    "term. The Fee is EUR 147,000 per year and is invoiced on 1 March 2027 for the com-\ning year."
)


@pytest.mark.parametrize(
    "quote",
    [
        "giving ninety (90) days' written notice",
        "GIVING   ninety (90)\ndays’ written notice",
        "“The Fee is EUR 147,000 per year”",
        "invoiced on 1 March 2027 for the coming year.",
    ],
)
def test_typography_and_line_breaks_do_not_matter(quote):
    assert contains_quote(TEXT, quote)


@pytest.mark.parametrize(
    "quote", ["giving sixty (60) days' written notice", "EUR 147,000 per month", "days", "", "   ", "……"]
)
def test_words_that_are_not_there_or_say_too_little_are_no_quote(quote):
    assert not contains_quote(TEXT, quote)


def test_a_wrong_letter_is_forgiven_only_in_a_scan():
    quote = "Either party may terminate this Agreernent by giving"
    assert not contains_quote(TEXT, quote)
    assert contains_quote(TEXT, quote, by_ocr=True)


@pytest.mark.parametrize(
    "quote",
    [
        "The Fee is EUR 141,000 per year and is invoiced",
        "per year and is invoiced on 7 March 2027 for the coming",
        "by giving ninety (30) days’ written notice before the end",
    ],
)
def test_a_wrong_number_or_day_is_never_forgiven(quote):
    assert not contains_quote(TEXT, quote, by_ocr=True)


@given(st.data())
def test_every_piece_of_a_text_is_a_quote_of_it(data):
    plain = " ".join(TEXT.replace("com-\ning", "coming").split())
    start = data.draw(st.integers(0, len(plain) - 1))
    piece = plain[start : data.draw(st.integers(start, len(plain)))]
    assume(len(piece.strip(" .\"'…’")) >= 12)
    assert contains_quote(TEXT, piece)
