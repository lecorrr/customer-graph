"""The wording of contracts, amendments, notes and release notes."""

from dataclasses import dataclass
from datetime import date

from larkmoor.world import names
from larkmoor.world.letters import MONTHS
from larkmoor.world.model import Amendment, Contract, Issue, Territory

NUMBER_WORDS = {
    1: "one", 2: "two", 3: "three", 4: "four", 8: "eight", 12: "twelve", 24: "twenty-four", 30: "thirty",
    45: "forty-five", 60: "sixty", 90: "ninety", 120: "one hundred and twenty", 150: "one hundred and fifty",
    180: "one hundred and eighty",
}  # fmt: skip
LAW = {
    Territory.NORDICS: "Norway",
    Territory.DACH: "Germany",
    Territory.UKI: "England and Wales",
    Territory.NORTH_AMERICA: "the State of New York",
}


@dataclass(frozen=True, slots=True)
class Block:
    """``kind`` is ``heading``, ``text`` or ``item``."""

    kind: str
    text: str


@dataclass(frozen=True, slots=True)
class Paper:
    title: str
    blocks: tuple[Block, ...]


def written(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def in_words(number: int) -> str:
    return f"{NUMBER_WORDS[number]} ({number})"


def contract_paper(contract: Contract) -> Paper:
    customer, terms = contract.customer, contract.original
    products = ", ".join(names.PRODUCTS[code] for code in customer.products)
    clauses = (
        (
            "Parties and subject",
            f"This agreement is made between Larkmoor Software Ltd (“Larkmoor”) and {customer.legal_name}, "
            f"{customer.country} (“the Customer”). Larkmoor grants the Customer the right to use the following "
            f"products and provides support for them: {products}.",
        ),
        (
            "Term",
            f"The agreement starts on {written(contract.starts_on)} and runs until {written(terms.ends_on)}. "
            f"It then renews for further periods of {in_words(terms.renewal_months)} months each, unless a party "
            f"ends it under clause 3.",
        ),
        (
            "Notice",
            f"Either party may end the agreement at the end of the current term. The written notice must reach the "
            f"other party no later than {in_words(terms.notice_days)} days before the end of the term. A notice that "
            f"arrives later has no effect for the current term.",
        ),
        (
            "Fees",
            f"The annual fee is {contract.currency} {contract.annual_fee:,}, payable in advance within thirty (30) "
            f"days of the invoice date. When the agreement renews, Larkmoor may raise the annual fee by no more than "
            f"{terms.uplift_cap_pct:g} percent.",
        ),
        (
            "Support",
            f"Larkmoor answers a case of priority 1 within {in_words(terms.p1_response_hours)} hours at any time of "
            f"the day. Cases of priority 2 are answered within sixteen (16) hours and all others within three "
            f"working days.",
        ),
        (
            "Changes to the products",
            "Larkmoor may change the products with a new release, provided that the main functions remain available. "
            "Statements about future functions bind Larkmoor only if they are made in writing and name a date.",
        ),
        (
            "Data protection",
            "Larkmoor processes personal data only on the instructions of the Customer. Details are set out in the "
            "data processing agreement, which forms Annex B.",
        ),
        (
            "Liability",
            "Each party is liable without limit for intent and gross negligence. In all other cases liability is "
            "limited to the annual fee of the year in which the damage occurred.",
        ),
        ("Law", f"This agreement is governed by the law of {LAW[customer.territory]}."),
    )
    blocks = [Block("text", f"Contract number {contract.number}")]
    for number, (heading, text) in enumerate(clauses, start=1):
        blocks += [Block("heading", f"{number}. {heading}"), Block("text", text)]
    blocks += _signatures(contract, contract.signed_on)
    return Paper("Software Subscription Agreement", tuple(blocks))


def _signatures(contract: Contract, signed_on: date) -> list[Block]:
    return [
        Block("heading", "Signatures"),
        Block(
            "text",
            f"Signed on {written(signed_on)} for Larkmoor Software Ltd and for {contract.customer.legal_name}.",
        ),
    ]


def amendment_paper(contract: Contract, amendment: Amendment) -> Paper:
    changes = []
    if amendment.notice_days:
        changes.append(
            f"Clause 3 (Notice) is changed. The written notice must reach the other party no later than "
            f"{in_words(amendment.notice_days)} days before the end of the term."
        )
    if amendment.uplift_cap_pct:
        changes.append(
            f"Clause 4 (Fees) is changed. When the agreement renews, Larkmoor may raise the annual fee by no more "
            f"than {amendment.uplift_cap_pct:g} percent."
        )
    if amendment.p1_response_hours:
        changes.append(
            f"Clause 5 (Support) is changed. Larkmoor answers a case of priority 1 within "
            f"{in_words(amendment.p1_response_hours)} hours."
        )
    opening = (
        f"This amendment changes contract {contract.number} between Larkmoor Software Ltd and "
        f"{contract.customer.legal_name}. It takes effect on the day it is signed."
    )
    blocks = [Block("text", opening)]
    for number, text in enumerate(changes, start=1):
        blocks += [Block("heading", f"{number}. Change"), Block("text", text)]
    blocks += [
        Block("heading", f"{len(changes) + 1}. Everything else"),
        Block("text", "All other clauses of the contract remain in force without change."),
        *_signatures(contract, amendment.signed_on),
    ]
    return Paper(f"Amendment No. {amendment.number}", tuple(blocks))


def release_paper(product: str, release: str, released_on: date, fixed: list[Issue]) -> Paper:
    name = names.PRODUCTS[product]
    blocks = [Block("text", f"{name} {release} was released on {written(released_on)}.")]
    for heading, kind in (("New in this release", "New Feature"), ("Fixed in this release", "Bug")):
        lines = [f"{issue.key}: {issue.summary}" for issue in fixed if issue.kind == kind]
        blocks.append(Block("heading", heading))
        blocks += [Block("item", line) for line in lines] or [Block("text", "Nothing in this section.")]
    return Paper(f"{name} {release}: release notes", tuple(blocks))
