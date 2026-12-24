"""What was promised to whom. The letters and notes put these into words."""

import random
from dataclasses import dataclass, replace
from datetime import date, timedelta

from larkmoor.world.engineering import PLAN, label_of
from larkmoor.world.model import Customer, Issue, Timeline
from larkmoor.world.seeded import between, dice, workday
from larkmoor.world.span import CLOSING


@dataclass(frozen=True, slots=True)
class Promise:
    """A feature with a date, or an explicit refusal to give one (``due`` is ``None``)."""

    customer: Customer
    issue: Issue
    release: str | None
    due: date | None
    said_on: date
    in_notes: bool
    names_issue: bool
    moved: "Promise | None" = None


def build_promises(
    seed: int, customers: tuple[Customer, ...], features: dict[str, Timeline[Issue]]
) -> tuple[Promise, ...]:
    promises = []
    for customer in customers:
        rng = dice(seed, "promises", customer.key)
        for timeline in features.values():
            first = timeline.versions[0].value
            if first is None or label_of(customer) not in first.customer_labels:
                continue
            promise = _promise(rng, customer, timeline, first)
            if promise:
                promises.append(promise)
    return tuple(promises)


def _promise(rng: random.Random, customer: Customer, timeline: Timeline[Issue], first: Issue) -> Promise | None:
    known_from = timeline.created_at.date() + timedelta(days=5)
    release = first.fix_version
    if release is None or rng.random() < 0.25:
        said_on = workday(between(rng, known_from, CLOSING.date() - timedelta(days=30)))
        return Promise(customer, first, None, None, said_on, rng.random() < 0.3, names_issue=False)
    due = _spoken_date(rng, PLAN[release])
    earliest = max(known_from, due - timedelta(days=170))
    latest = min(due - timedelta(days=50), CLOSING.date() - timedelta(days=10))
    if earliest >= latest:
        return None
    promise = Promise(
        customer=customer,
        issue=first,
        release=release,
        due=due,
        said_on=workday(between(rng, earliest, latest)),
        in_notes=rng.random() < 0.3,
        names_issue=rng.random() < 0.35,
    )
    moved_at = next((v for v in timeline.versions if v.value and v.value.fix_version != release), None)
    if moved_at and moved_at.value and moved_at.value.fix_version and rng.random() < 0.6:
        said_on = workday(moved_at.at.date() + timedelta(days=rng.randint(1, 6)))
        if said_on < CLOSING.date():
            later = moved_at.value.fix_version
            moved = replace(promise, release=later, due=_spoken_date(rng, PLAN[later]), said_on=said_on, in_notes=False)
            return replace(promise, moved=moved)
    return promise


def _spoken_date(rng: random.Random, planned: date) -> date:
    """People promise the release day, or round it up to the end of the month."""
    if rng.random() < 0.6:
        return planned
    following = date(planned.year + planned.month // 12, planned.month % 12 + 1, 1)
    return following - timedelta(days=1)
