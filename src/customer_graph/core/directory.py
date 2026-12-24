"""The people and groups of Microsoft Entra ID, and the access rules no API can tell us."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field


class AccessRules(BaseModel):
    """Who may read what where a system keeps that in a place we cannot ask.

    Names are group names in Entra ID."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Names of customers and products are known to everybody in the company.
    all_staff: str
    # Salesforce hides prices by profile, and a profile says nothing about groups.
    price_groups: tuple[str, ...] = Field(min_length=1)
    # Clari's API does not say who may see a forecast.
    forecast_groups: tuple[str, ...] = Field(min_length=1)
    # ServiceNow decides by script. The key is the assignment group of a case, "*" is every other.
    case_groups: dict[str, tuple[str, ...]]
    # Whose mailboxes are read. Mail between colleagues is never collected.
    mailbox_groups: tuple[str, ...] = Field(min_length=1)


@dataclass(frozen=True, slots=True)
class Person:
    oid: str
    name: str
    email: str
    sign_in_name: str
    """What a person types to sign in, and what Power BI knows them by. It often looks like the
    address and need not be the same."""
    title: str | None


@dataclass(slots=True)
class Directory:
    """Translates the names other systems use into Entra ids. What it does not know gets no access."""

    groups: dict[str, str] = field(default_factory=dict)
    people: dict[str, Person] = field(default_factory=dict)
    members: dict[str, frozenset[str]] = field(default_factory=dict)
    unknown: set[str] = field(default_factory=set)

    def group(self, name: str) -> str | None:
        return self._find(self.groups, name)

    def user(self, email: str) -> str | None:
        person = self._find(self.people, email.lower())
        return person.oid if person else None

    def group_ids(self, names: Iterable[str]) -> set[str]:
        return {oid for name in names if (oid := self.group(name))}

    def people_in(self, names: Iterable[str]) -> set[str]:
        return {person for oid in self.group_ids(names) for person in self.members.get(oid, frozenset())}

    def groups_of(self, oid: str) -> set[str]:
        return {group for group, members in self.members.items() if oid in members}

    def _find[T](self, table: dict[str, T], name: str) -> T | None:
        found = table.get(name)
        if found is None:
            self.unknown.add(name)
        return found
