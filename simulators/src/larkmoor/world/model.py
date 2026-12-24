"""What exists in the world. Everything that changes keeps its versions, so any moment can be shown."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum


@dataclass(frozen=True, slots=True)
class Version[T]:
    """The state of a record from ``at`` on; ``None`` means it was deleted."""

    at: datetime
    value: T | None


@dataclass(frozen=True, slots=True)
class Timeline[T]:
    key: str
    versions: tuple[Version[T], ...]

    def at(self, now: datetime) -> Version[T] | None:
        """The version a system shows at ``now``, or nothing if the record does not exist yet."""
        seen = [version for version in self.versions if version.at <= now]
        return seen[-1] if seen else None

    @property
    def created_at(self) -> datetime:
        return self.versions[0].at


class Group(StrEnum):
    ALL_STAFF = "All Staff"
    SALES_NORDICS = "Sales Nordics"
    SALES_DACH = "Sales DACH"
    SALES_UKI = "Sales UK and Ireland"
    SALES_NA = "Sales North America"
    SUCCESS = "Customer Success"
    SUPPORT = "Support"
    ENGINEERING = "Engineering"
    SECURITY = "Security Response"
    LEGAL = "Legal"
    REVENUE = "Revenue Leadership"


class Territory(StrEnum):
    NORDICS = "Nordics"
    DACH = "DACH"
    UKI = "UK and Ireland"
    NORTH_AMERICA = "North America"


SALES_GROUP = {
    Territory.NORDICS: Group.SALES_NORDICS,
    Territory.DACH: Group.SALES_DACH,
    Territory.UKI: Group.SALES_UKI,
    Territory.NORTH_AMERICA: Group.SALES_NA,
}


@dataclass(frozen=True, slots=True)
class Staff:
    oid: str
    first: str
    last: str
    title: str
    territory: Territory | None
    groups: tuple[Group, ...]

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}"

    @property
    def email(self) -> str:
        return f"{self.first}.{self.last}@larkmoor.example".lower().replace(" ", "")

    @property
    def sign_in_name(self) -> str:
        """Differs from the address, as in many real companies, so that nobody takes one for the other."""
        return f"{self.first[0]}{self.last}@larkmoor.example".lower().replace(" ", "")


@dataclass(frozen=True, slots=True)
class Customer:
    key: str
    number: str
    name: str
    legal_name: str
    country: str
    territory: Territory
    domain: str
    tier: int
    products: tuple[str, ...]
    release: str
    owner: Staff
    success_manager: Staff
    # Never shown by any system: it decides how much trouble the generator makes.
    mood: str
    parent_key: str | None = None


@dataclass(frozen=True, slots=True)
class Contact:
    key: str
    customer: Customer
    first: str
    last: str
    title: str
    left_on: date | None = None

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}"

    @property
    def email(self) -> str:
        return f"{self.first}.{self.last}@{self.customer.domain}".lower().replace(" ", "")


@dataclass(frozen=True, slots=True)
class Terms:
    """What a contract says once its amendments are applied."""

    ends_on: date
    notice_days: int
    renewal_months: int
    uplift_cap_pct: float
    p1_response_hours: int


@dataclass(frozen=True, slots=True)
class Amendment:
    number: int
    signed_on: date
    notice_days: int | None = None
    uplift_cap_pct: float | None = None
    p1_response_hours: int | None = None


@dataclass(frozen=True, slots=True)
class Contract:
    number: str
    customer: Customer
    starts_on: date
    signed_on: date
    annual_fee: int
    currency: str
    original: Terms
    amendments: tuple[Amendment, ...]
    scanned: bool

    def terms_at(self, day: date) -> Terms:
        terms = self.original
        for amendment in self.amendments:
            if amendment.signed_on <= day:
                terms = Terms(
                    ends_on=terms.ends_on,
                    notice_days=amendment.notice_days or terms.notice_days,
                    renewal_months=terms.renewal_months,
                    uplift_cap_pct=amendment.uplift_cap_pct or terms.uplift_cap_pct,
                    p1_response_hours=amendment.p1_response_hours or terms.p1_response_hours,
                )
        return terms


@dataclass(frozen=True, slots=True)
class Account:
    """A customer as Salesforce knows it. A customer can have two of these, by mistake."""

    sf_id: str
    customer: Customer
    name: str
    number: str | None
    website: str | None


@dataclass(frozen=True, slots=True)
class Company:
    """A customer as ServiceNow knows it, typed in by the support desk."""

    sys_id: str
    customer: Customer
    number: str
    name: str
    website: str | None


@dataclass(frozen=True, slots=True)
class Opportunity:
    sf_id: str
    name: str
    customer: Customer
    kind: str
    owner: Staff
    stage: str
    amount: int
    currency: str
    close_date: date
    forecast_category: str
    next_step: str | None


@dataclass(frozen=True, slots=True)
class Forecast:
    """One submission of a sales rep for a quarter, as Clari keeps it."""

    staff: Staff
    quarter: str
    kind: str
    amount: int
    submitted_at: datetime


@dataclass(frozen=True, slots=True)
class Release:
    product: str
    name: str
    released_on: date | None
    planned_on: date


@dataclass(frozen=True, slots=True)
class Issue:
    key: str
    number: int
    product: str
    kind: str
    summary: str
    description: str
    priority: str
    status: str
    resolution: str | None
    fix_version: str | None
    customer_labels: tuple[str, ...]
    restricted: bool


@dataclass(frozen=True, slots=True)
class Case:
    number: str
    customer: Customer
    contact: Contact
    product: str
    release: str
    priority: int
    subject: str
    description: str
    group: Group
    state: str
    opened_at: datetime
    responded_at: datetime | None
    resolved_at: datetime | None
    issue_key: str | None


@dataclass(frozen=True, slots=True)
class Mail:
    message_id: str
    conversation: str
    sent_at: datetime
    sender: tuple[str, str]
    to: tuple[tuple[str, str], ...]
    cc: tuple[tuple[str, str], ...]
    subject: str
    html: str
    # The staff who have it in their mailbox.
    holders: tuple[Staff, ...]


@dataclass(frozen=True, slots=True)
class File:
    item_id: str
    site: str
    folder: str
    name: str
    mime: str
    author: Staff
    # Groups and people the file is shared with.
    shared_with: tuple[Group | Staff, ...]
    content: Callable[[], bytes]


@dataclass(frozen=True, slots=True)
class Commitment:
    """A promise made to a customer in writing. Extraction is scored against these."""

    key: str
    customer: Customer
    feature: str
    issue_key: str
    due: date
    made_on: date
    made_by: Staff
    # The e-mail or the notes it was made in, and whether they name the Jira issue.
    source_id: str
    names_issue: bool
    replaces: str | None = None


@dataclass(frozen=True, slots=True)
class World:
    seed: int
    starts_at: datetime
    ends_at: datetime
    staff: tuple[Staff, ...]
    customers: tuple[Customer, ...]
    contacts: tuple[Timeline[Contact], ...]
    accounts: tuple[Timeline[Account], ...]
    companies: tuple[Timeline[Company], ...]
    opportunities: tuple[Timeline[Opportunity], ...]
    contracts: tuple[Contract, ...]
    forecasts: tuple[Forecast, ...]
    releases: tuple[Release, ...]
    issues: tuple[Timeline[Issue], ...]
    cases: tuple[Timeline[Case], ...]
    mails: tuple[Timeline[Mail], ...]
    files: tuple[Timeline[File], ...]
    commitments: tuple[Commitment, ...]
