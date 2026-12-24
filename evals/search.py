"""Measures the search on its own: is the passage that holds the answer among the first hits?

No model is asked. If the passage is not found, no model can answer from it, so this comes first."""

from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from random import Random

from customer_graph.graph import RANKINGS, FoundPassage, Graphs, Ranking
from evals.company import Company
from evals.facts import Fact, amount, count, percent, words
from evals.references import ids_of
from evals.statistics import share
from larkmoor.world.model import Customer, Group, Staff

DEPTHS = (1, 3, 8)

# What people type. {c} is the customer, {f} the promised feature. The words of the contract are
# avoided in half of them.
TERMS: dict[str, tuple[str, ...]] = {
    "notice_days": ("When can {c} give notice?", "How can {c} get out of the contract?", "notice period {c}"),
    "p1_response_hours": ("How fast do we have to answer an urgent case from {c}?", "priority 1 response time {c}"),
    "uplift_cap_pct": ("How much may the price for {c} go up at the renewal?", "increase of the annual fee {c}"),
    "annual_fee": ("What does {c} pay per year?", "annual fee {c}"),
}
CLAUSES = {"data protection": "Data protection", "liability": "Liability", "changes to the products": "Changes"}
PROMISES = ("When does {c} get {f}?", "delivery date for {f}", "What did we tell {c} about {f}?")


@dataclass(frozen=True, slots=True)
class Search:
    kind: str
    asker: Staff
    customer: Customer | None
    text: str
    is_answer: Callable[[FoundPassage], bool]
    held_out: bool


def searches(company: Company) -> Iterator[Search]:
    customers = sorted(company.customers)
    Random("search").shuffle(customers)  # noqa: S311  # the same halves every time are the point
    held_out = set(customers[: len(customers) // 2])
    for customer in company.world.customers:
        papers = {f"file/{f.item_id}" for f in company.files if (f.site, f.folder) == ("Contracts", customer.name)}
        for number, (term, texts) in enumerate(TERMS.items()):
            fact = _term(term, company.terms[customer.key][term])
            text = texts[(number + len(customer.key)) % len(texts)].format(c=customer.name)
            yield Search(term, customer.owner, customer, text, _holds(papers, fact), customer.key in held_out)
        number = company.terms[customer.key]["number"]
        topic, heading = list(CLAUSES.items())[len(customer.name) % len(CLAUSES)]
        text = f"What does {number} say about {topic}?"
        yield Search("clause", customer.owner, None, text, _clause(papers, heading), customer.key in held_out)
    yield from _promises(company, held_out)
    agents = company.team(Group.SUPPORT)
    open_to_support = {case.issue_key for case in company.cases if case.group is not Group.SECURITY}
    for number, issue in enumerate(key for key in company.truth["affected"] if key in open_to_support):
        asker, text = agents[number % len(agents)], f"Who complained about {issue}?"
        yield Search("record number", asker, None, text, _names(issue), number % 2 == 1)


def _promises(company: Company, held_out: set[str]) -> Iterator[Search]:
    for number, promise in enumerate(company.promises):
        customer = company.customers[promise["customer"]]
        askers = [p for p in (customer.owner, customer.success_manager) if company.may_read(p, promise["source"])]
        text = PROMISES[number % len(PROMISES)].format(c=customer.name, f=promise["feature"])
        sources = {f"mail/{promise['source']}", f"file/{promise['source']}"}
        is_answer = _holds(sources, words(promise["feature"]))
        yield Search("promise", askers[0], customer, text, is_answer, customer.key in held_out)


def _term(term: str, value: int | float) -> Fact:
    match term:
        case "notice_days":
            return count(int(value), "days", "day")
        case "p1_response_hours":
            return count(int(value), "hours", "hour")
        case "uplift_cap_pct":
            return percent(value)
    return amount(int(value))


def _holds(documents: set[str], fact: Fact) -> Callable[[FoundPassage], bool]:
    # Contracts write "sixty (60) days".
    return lambda passage: passage.parent_id in documents and fact.is_in(passage.text.replace("(", "").replace(")", ""))


def _clause(documents: set[str], heading: str) -> Callable[[FoundPassage], bool]:
    return lambda passage: passage.parent_id in documents and heading in (passage.heading or "")


def _names(record: str) -> Callable[[FoundPassage], bool]:
    return lambda passage: record in passage.text or passage.parent_id.endswith(record)


@dataclass(frozen=True, slots=True)
class Hits:
    """At which place the answer stood, by kind of question. None if it was not there."""

    places: dict[str, list[int | None]]

    def lines(self) -> list[str]:
        rows = [*self.places.items(), ("all", [place for places in self.places.values() for place in places])]
        return [
            f"| {kind} | " + " | ".join(share(_within(places, depth), len(places)) for depth in DEPTHS) + " |"
            for kind, places in rows
        ]


def _within(places: Sequence[int | None], depth: int) -> int:
    return sum(place is not None and place <= depth for place in places)


def measure(asked: Sequence[Search], graphs: Graphs, rankings: Sequence[Ranking] = RANKINGS) -> Hits:
    places: dict[str, list[int | None]] = defaultdict(list)
    for search in asked:
        customer = search.customer.number if search.customer else None
        found = graphs.for_person(ids_of(search.asker)).search(search.text, customer, max(DEPTHS), rankings)
        hits = (place for place, passage in enumerate(found, start=1) if search.is_answer(passage))
        places[search.kind].append(next(hits, None))
    return Hits(dict(places))
