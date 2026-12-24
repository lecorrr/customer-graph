"""The measures of reading have to give full marks to a finder that knows the answers, and none to
one that finds nothing. Otherwise their numbers say nothing about the real ones."""

import pytest
from evals.read import ExpectedPromise, letters, read_all, table

from customer_graph.reading.seen import SeenConcern, SeenPromise

LETTERS = {letter.id: letter for letter in letters()}


class Knowing:
    """Reports what is expected, each time with the whole passage as its quote."""

    name = "knowing"

    def promises(self, reading):
        letter = LETTERS[reading.document.removeprefix("mail/")]
        return [self._promise(reading, expected) for expected in letter.promises]

    def concerns(self, reading):
        letter = LETTERS[reading.document.removeprefix("mail/")]
        first = reading.passages[0]
        return [SeenConcern(passage=first.number, quote=first.text, kind=kind) for kind in letter.concerns]

    @staticmethod
    def _promise(reading, expected: ExpectedPromise) -> SeenPromise:
        feature, passage = next(
            (words, passage)
            for passage in reading.passages
            for words in expected.feature
            if words.casefold() in passage.text.casefold()
        )
        return SeenPromise(
            passage=passage.number, quote=passage.text, feature=feature, due_on=expected.due, issue_key=None
        )


class Silent:
    name = "silent"

    def promises(self, reading):
        return []

    concerns = promises


class Inventing(Silent):
    """Quotes words that are not in the letter."""

    def concerns(self, reading):
        return [SeenConcern(passage=1, quote="We are leaving you for good.", kind="other supplier")]


def test_every_expected_finding_can_be_proved_by_its_letter():
    results = read_all(Knowing(), list(LETTERS.values()))
    assert [(r.letter, r.missed, r.invented, r.refused) for r in results if r.missed or r.invented or r.refused] == []


def test_who_finds_nothing_gets_nothing():
    results = read_all(Silent(), list(LETTERS.values()))
    assert sum(len(result.found) for result in results) == 0
    assert "nothing was reported" in table("silent", results)


def test_an_invented_quote_is_refused_and_not_counted_as_a_finding():
    theirs = [letter for letter in LETTERS.values() if letter.kind == "their mail"]
    results = read_all(Inventing(), theirs)
    assert sum(result.refused for result in results) == len(theirs)
    assert not any(result.found or result.invented for result in results)


@pytest.mark.parametrize("prefix", ["ours", "theirs"])
def test_a_good_part_of_the_letters_holds_nothing_to_find(prefix):
    """Otherwise a finder that reports something every time would look good."""
    group = [letter for letter in LETTERS.values() if letter.id.startswith(prefix)]
    empty = [letter for letter in group if not letter.promises and not letter.concerns]
    assert len(empty) / len(group) > 0.4
