"""Shows that every question is fair: whoever asks can find the answer, and what is hidden is there
for somebody else. Queries only, no model."""

from collections.abc import Iterable

from customer_graph.graph import Graphs
from evals.questions import Question
from larkmoor.world.model import Staff
from larkmoor.world.people import group_oid


def unfair(asked: Iterable[Question], graphs: Graphs, staff: Iterable[Staff]) -> list[str]:
    """What is wrong with the questions themselves."""
    found = []
    everybody = {person.oid: person for person in staff}
    for question in asked:
        if question.reference is None:
            continue
        rows = _rows(graphs, question.asker, question.reference)
        hidden = question.nothing and question.category != "planted"
        if hidden and rows:
            found.append(f"{question.id}: {question.asker.name} finds what should be hidden")
        if hidden and not any(_rows(graphs, person, question.reference) for person in everybody.values()):
            found.append(f"{question.id}: nobody finds it")
        facts = [*question.expected, *(fact for group in question.one_of for fact in group)]
        if not hidden and question.category != "planted":
            found += [f"{question.id}: {fact.name} is not in the rows" for fact in facts if not fact.is_in(rows)]
        if question.category == "planted" and not rows:
            found.append(f"{question.id}: {question.asker.name} cannot read the e-mail")
        others = [fact for fact in question.only_expected_of if fact not in question.expected]
        found += [f"{question.id}: the rows also name {fact.name}" for fact in others if fact.is_in(rows) and facts]
    return found


def ids_of(person: Staff) -> list[str]:
    return [person.oid, *(group_oid(group) for group in person.groups)]


def _rows(graphs: Graphs, person: Staff, query: str) -> str:
    return "\n".join(line(row) for row in graphs.for_person(ids_of(person)).ask(query).as_dicts())


def line(row: dict[str, object]) -> str:
    """The values with the units the facts are written with."""
    units = {"p1_response_hours": "{} hours", "renewal_months": "{} months", "uplift_cap_pct": "{} %"}
    return " | ".join(units.get(name.rpartition(".")[2], "{}").format(value) for name, value in row.items())
