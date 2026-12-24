"""Compares each claim with the evidence it cites. The model proposes, this decides.

Code can check that the evidence exists, that a quote was really written, and that every number,
day, record number and customer in the claim stands in the evidence. It cannot check the words
between them; the evaluations measure those."""

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from customer_graph.assistant.answer import Citation, Claim
from customer_graph.assistant.evidence import Evidence, EvidenceLog
from customer_graph.core.facts_in_text import dates_in, ids_in, numbers_in
from customer_graph.core.quotes import contains_quote


@dataclass(frozen=True, slots=True)
class Refused:
    claim: Claim
    reason: str


@dataclass(frozen=True, slots=True)
class ClaimChecker:
    evidence: EvidenceLog
    # What the person said themselves may be repeated without evidence.
    question: str
    today: str
    # The names of all customers the person may see, by id, and of all people.
    customers: Mapping[str, str]
    people: Collection[str]

    def check(self, claims: Collection[Claim]) -> tuple[list[Claim], list[Refused]]:
        passed, refused = [], []
        for claim in claims:
            if reason := self.problem_with(claim):
                refused.append(Refused(claim, reason))
            else:
                passed.append(claim)
        return passed, refused

    def problem_with(self, claim: Claim) -> str | None:
        if not claim.text.strip():
            return "it says nothing"
        if not claim.citations:
            return "it cites no evidence"
        for citation in claim.citations:
            if problem := self._problem_with_citation(citation):
                return problem
        return self._unsupported(claim)

    def _problem_with_citation(self, citation: Citation) -> str | None:
        if citation.evidence not in self.evidence:
            return f"there is no evidence {citation.evidence}"
        found = self.evidence[citation.evidence]
        if found.passage is None:
            return None
        if not citation.quote:
            return f"{found.id} is a passage and needs the exact words that support the claim"
        if not contains_quote(found.text, citation.quote, by_ocr=found.passage.by_ocr):
            return f"the quote does not stand in {found.id}: {citation.quote!r}"
        return None

    def _unsupported(self, claim: Claim) -> str | None:
        """What the claim says and neither the evidence nor the question does."""
        cited = [self.evidence[citation.evidence] for citation in claim.citations]
        support = "\n".join([self._all_text(found) for found in cited] + [self.question, self.today])
        names = {*self.customers.values(), *self.people}
        missing = [
            *(f"the day {day.isoformat()}" for day in sorted(dates_in(claim.text) - dates_in(support))),
            *(f"the record {name}" for name in sorted(ids_in(claim.text) - ids_in(support))),
            *(f"the name {name}" for name in sorted(_names_in(claim.text, names) - _names_in(support, names))),
        ]
        # "Three promises are late" may cite three rows, none of which holds the number three.
        known = numbers_in(support) | {Decimal(len({citation.evidence for citation in claim.citations}))}
        numbers = sorted(n for n in numbers_in(claim.text) if not _is_known(n, known))
        missing += [f"the number {number}" for number in numbers]
        return f"the cited evidence does not contain {', '.join(missing)}" if missing else None

    def _all_text(self, found: Evidence) -> str:
        """With the title of a document and the name of the customer it belongs to, which a row or a
        passage often leaves out."""
        records = [key for _, key in found.records]
        customers = [self.customers.get(key, "") for label, key in found.records if label == "Customer"]
        if found.passage:
            customers.append(self.customers.get(found.passage.customer_id or "", ""))
            records += [found.passage.title, found.passage.happened_at or ""]
        return "\n".join([found.text, *records, *customers])


def _is_known(number: Decimal, known: Collection[Decimal]) -> bool:
    """8.5 may stand for 8.54, because its writer shows that it was rounded. 9 may not."""
    if number in known:
        return True
    digits = number.as_tuple().exponent
    if not isinstance(digits, int) or digits >= 0:
        return False
    return any(value.quantize(number, ROUND_HALF_UP) == number for value in known)


def _names_in(text: str, names: Collection[str]) -> set[str]:
    """Longer names first, so that "Alpen Vita Leben" does not count as "Alpen Vita" too."""
    found = set()
    for name in sorted(names, key=len, reverse=True):
        text, count = re.subn(rf"(?<!\w){re.escape(name)}(?!\w)", " ", text, flags=re.IGNORECASE)
        if count:
            found.add(name)
    return found
