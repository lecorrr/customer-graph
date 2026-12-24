"""What the invented company knows to be true, as the questions need it."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from evals.facts import Fact
from larkmoor.truth import truth_at
from larkmoor.world.model import Customer, Group, Staff, Timeline, World


class Company:
    """The invented company as the questions need it."""

    def __init__(self, world: World, now: datetime) -> None:
        self.world, self.today = world, now.date()
        self.truth = truth_at(world, now)
        self.customers = {customer.key: customer for customer in world.customers}
        self.terms = {row["customer"]: row for row in self.truth["contracts"]}
        self.cases = today(world.cases, now)
        self.promises = [row for row in self.truth["commitments"] if not row["replaced"]]
        self.files, self.mails = today(world.files, now), today(world.mails, now)
        self.readers: dict[str, frozenset[Group | Staff]] = {
            file.item_id: frozenset(file.shared_with) for file in self.files
        }
        self.readers |= {mail.message_id: frozenset(mail.holders) for mail in self.mails}
        # People say "Silberbach Sach", Salesforce says "Silberbach Sachversicherung AG".
        self.names: dict[str, tuple[str, ...]] = {c.key: (c.name, c.legal_name) for c in world.customers}
        for account in today(world.accounts, now):
            names = self.names[account.customer.key]
            self.names[account.customer.key] = tuple(dict.fromkeys((*names, account.name)))

    def named(self, key: str) -> Fact:
        return Fact(self.customers[key].name, self.names[key])

    def everybody_named(self) -> tuple[Fact, ...]:
        return tuple(self.named(key) for key in self.names)

    def is_called(self, customer: Customer) -> str:
        """The condition of a query for this customer."""
        return f"c.name IN [{', '.join(repr(name) for name in self.names[customer.key])}]"

    def team(self, group: Group) -> list[Staff]:
        return [person for person in self.world.staff if group in person.groups]

    def may_read(self, person: Staff, source: str) -> bool:
        return not self.readers[source].isdisjoint({person, *person.groups})

    def may_read_contract(self, person: Staff, customer: Customer) -> bool:
        papers = [f.item_id for f in self.files if (f.site, f.folder) == ("Contracts", customer.name)]
        return all(self.may_read(person, paper) for paper in papers)

    def promises_for(self, person: Staff) -> list[dict[str, Any]]:
        return [promise for promise in self.promises if self.may_read(person, promise["source"])]


def today[T](timelines: Iterable[Timeline[T]], now: datetime) -> list[T]:
    """What a system shows at this moment. What was deleted is left out."""
    versions = [timeline.at(now) for timeline in timelines]
    return [version.value for version in versions if version and version.value]
