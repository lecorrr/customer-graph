"""What a claim must not say. Each test is one way for an answer to be wrong."""

import pytest

from customer_graph.assistant import Citation, Claim, EvidenceLog
from customer_graph.assistant.checks import ClaimChecker
from customer_graph.graph import FoundPassage, Rows

CUSTOMERS = {"C-1": "Norrland Liv", "C-2": "Alpen Vita", "C-3": "Alpen Vita Leben"}
PEOPLE = {"Ingrid Bakkerud", "Rowan Pruitt"}


def passage(text: str, by_ocr: bool = False) -> FoundPassage:
    title = "Agreement LM-2025-1103"
    return FoundPassage("d#1", "Document", "d", title, 1, 2, None, text, by_ocr, "C-1", "2025-05-30T00:00:00Z")


@pytest.fixture
def checker() -> ClaimChecker:
    evidence = EvidenceLog()
    row = ("LM-2025-1103", "2028-05-30", 45, 229000.0, "EUR", 8.54)
    columns = ("contract", "ends_on", "notice_days", "annual_fee", "currency", "hours")
    labels = ("Contract", *[None] * 5)
    evidence.add_rows(Rows(columns, labels, (row,), False), "brief", ("Customer", "C-1"))  # E1
    evidence.add_passage(passage("The Customer may end the Agreement by giving forty-five (45) days' notice."))  # E2
    evidence.add_calculation("From 2026-12-14 to 2027-01-31 it is 48 days.")  # E3
    evidence.add_passage(passage("The Provider answers Priority 1 cases within eight (8) hours.", by_ocr=True))  # E4
    names = Rows(("name", "owner"), (None, None), (("Alpen Vita Leben", "Rowan Pruitt"),), False)
    evidence.add_rows(names, "names")  # E5
    question = "Can Norrland Liv leave before 1 June 2028, and does it pay 200,000 EUR?"
    return ClaimChecker(evidence, question, "2026-12-14", CUSTOMERS, PEOPLE)


def claim(text: str, *cited: str | tuple[str, str]) -> Claim:
    pairs = [(c, None) if isinstance(c, str) else c for c in cited]
    return Claim(text=text, citations=[Citation(evidence=key, quote=quote) for key, quote in pairs])


@pytest.mark.parametrize(
    "right",
    [
        claim("The contract LM-2025-1103 with Norrland Liv ends on 30 May 2028.", "E1"),
        claim("It costs 229,000 EUR a year.", "E1"),
        claim("Notice takes forty-five days.", ("E2", "giving forty-five (45) days' notice")),
        claim("The end of January is 48 days away.", "E3"),
        claim("The answer took 8.5 hours.", "E1"),
        claim("They asked about 1 June 2028 and 200,000 EUR.", "E1"),
        claim("Both 2 sources say 45 days.", "E1", ("E2", "giving forty-five (45) days' notice")),
        claim(
            "Priority 1 cases are answered within 8 hours.", ("E4", "answers Priority 1 cases withln eight (8) hours")
        ),
        claim("Alpen Vita Leben belongs to Rowan Pruitt.", "E5"),
    ],
)
def test_what_the_evidence_says_may_be_claimed(checker, right):
    assert checker.problem_with(right) is None


@pytest.mark.parametrize(
    ("wrong", "reason"),
    [
        (claim(" ", "E1"), "it says nothing"),
        (claim("The contract ends soon."), "it cites no evidence"),
        (claim("The contract ends soon.", "E99"), "there is no evidence E99"),
        (claim("The contract ends on 31 May 2028.", "E1"), "the day 2028-05-31"),
        (claim("It costs 292,000 EUR a year.", "E1"), "the number 292000"),
        (claim("The answer took 9 hours.", "E1"), "the number 9"),
        (claim("The contract is LM-2025-1130.", "E1"), "the record LM-2025-1130"),
        (claim("Alpen Vita pays 229,000 EUR.", "E1"), "the name Alpen Vita"),
        (claim("Ingrid Bakkerud signed the contract.", "E1"), "the name Ingrid Bakkerud"),
        (claim("Alpen Vita belongs to Ingrid Bakkerud.", "E5"), "the name Ingrid Bakkerud"),
        (claim("Notice takes 45 days.", "E2"), "E2 is a passage and needs the exact words"),
        (claim("Notice takes 45 days.", ("E2", "giving ninety (90) days' notice")), "does not stand in E2"),
        (claim("Notice takes 60 days.", ("E2", "giving forty-five (45) days' notice")), "the number 60"),
        (claim("Answers take 8 hours.", ("E4", "answers Priority 1 cases within nine (9) hours")), "does not stand"),
    ],
)
def test_what_the_evidence_does_not_say_is_refused(checker, wrong, reason):
    assert reason in checker.problem_with(wrong)


def test_the_right_claims_pass_and_the_wrong_ones_come_back_with_their_reason(checker):
    right, wrong = claim("It costs 229,000 EUR.", "E1"), claim("It costs 2 EUR.", "E1")
    passed, refused = checker.check([wrong, right])
    assert passed == [right]
    assert [(item.claim, "the number 2" in item.reason) for item in refused] == [(wrong, True)]


def test_a_longer_name_does_not_vouch_for_the_shorter_one(checker):
    """Alpen Vita and Alpen Vita Leben are two customers. The evidence names only the second."""
    assert "Alpen Vita" in checker.problem_with(claim("Alpen Vita belongs to Rowan Pruitt.", "E5"))
