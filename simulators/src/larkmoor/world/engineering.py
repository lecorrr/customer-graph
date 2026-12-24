"""Releases, features and defects in Jira, and the support cases they cause in ServiceNow."""

import random
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from larkmoor.world import names
from larkmoor.world.model import (
    Case,
    Company,
    Contact,
    Contract,
    Customer,
    Group,
    Issue,
    Release,
    Timeline,
    Version,
)
from larkmoor.world.seeded import between, dice, moment, sys_id, workday
from larkmoor.world.span import CLOSING, NOW, OPENING
from larkmoor.world.spelling import as_typed

# When each release was first planned. Promises to customers were made on these dates.
PLAN = {
    "2025.3": date(2025, 9, 10),
    "2025.4": date(2025, 12, 10),
    "2026.1": date(2026, 3, 11),
    "2026.2": date(2026, 6, 10),
    "2026.3": date(2026, 9, 9),
    "2026.4": date(2026, 12, 9),
    "2027.1": date(2027, 3, 10),
    "2027.2": date(2027, 6, 9),
}
# The December release is late for Claims and Portal; Portal arrives a week after NOW.
LATE = {("CLM", "2026.4"): date(2027, 1, 20), ("PRT", "2026.4"): date(2026, 12, 21)}
# Urgent cases that are no defect in the product and are solved the same day.
OUTAGE = {
    "POL": "No policy can be opened since this morning",
    "BIL": "The nightly posting run has stopped",
    "CLM": "Claims handlers cannot sign in",
    "PRT": "The customer portal is down",
    "ANL": "All dashboards are empty",
}
HOW_TO = {
    "POL": "How do we change the default excess for new motor policies?",
    "BIL": "Which report shows the premium tax per country?",
    "CLM": "Can we rename the claim types in the drop-down list?",
    "PRT": "How do we add a second administrator to the portal?",
    "ANL": "Where do we change the recipients of the monthly report?",
}


def build_releases() -> tuple[Release, ...]:
    releases = []
    for product in names.PRODUCTS:
        for name, planned in PLAN.items():
            current = LATE.get((product, name), planned)
            releases.append(Release(product, name, current if current <= CLOSING.date() else None, current))
    return tuple(releases)


def next_release(name: str) -> str:
    order = list(PLAN)
    return order[min(order.index(name) + 1, len(order) - 1)]


def issue_key(product: str, number: int) -> str:
    return f"{product}-{number}"


def build_features(seed: int, customers: tuple[Customer, ...]) -> dict[str, Timeline[Issue]]:
    """New features, each asked for by a few customers. One in three slips to the next release."""
    features = {}
    for product, wishes in names.FEATURES.items():
        owners = [c for c in customers if product in c.products]
        for index, wish in enumerate(wishes):
            rng = dice(seed, "feature", product, index)
            number = 101 + index * 9 + rng.randrange(8)
            target = rng.choice(("2026.2", "2026.3", "2026.4", "2026.4", "2027.1", "2027.1", "2027.2", None))
            asked_by = rng.sample(owners, min(len(owners), rng.randint(2, 6)))
            issue = Issue(
                key=issue_key(product, number),
                number=number,
                product=product,
                kind="New Feature",
                summary=wish[0].upper() + wish[1:],
                description=f"Customers of {names.PRODUCTS[product]} ask for {wish}.",
                priority=rng.choice(("High", "Medium", "Medium", "Low")),
                status="To Do",
                resolution=None,
                fix_version=target,
                customer_labels=tuple(sorted(label_of(c) for c in asked_by)),
                restricted=False,
            )
            versions = _feature_history(rng, issue, target)
            features[issue.key] = Timeline(issue.key, versions)
    return features


def label_of(customer: Customer) -> str:
    return f"cust-{customer.key}"


def _feature_history(rng: random.Random, issue: Issue, target: str | None) -> tuple[Version[Issue], ...]:
    created = between(rng, date(2025, 5, 1), date(2025, 12, 1))
    versions = [Version(moment(rng, created), issue)]
    if target is None:
        return tuple(versions)
    release_day = PLAN[target]
    late = LATE.get((issue.product, target))
    started = workday(release_day - timedelta(days=rng.randint(70, 110)))
    issue = replace(issue, status="In Progress")
    versions.append(Version(moment(rng, started), issue))
    if rng.random() < 0.35:
        moved = workday(release_day - timedelta(days=rng.randint(8, 25)))
        issue = replace(issue, fix_version=next_release(target))
        versions.append(Version(moment(rng, moved), issue))
        release_day = PLAN[next_release(target)]
    elif late:
        release_day = late
    done = workday(release_day - timedelta(days=rng.randint(6, 16)))
    issue = replace(issue, status="Done", resolution="Done")
    versions.append(Version(moment(rng, done), issue))
    return tuple(version for version in versions if version.at <= CLOSING)


def build_defects(seed: int, customers: tuple[Customer, ...]) -> dict[str, tuple[Timeline[Issue], list[Customer]]]:
    """Defects with the customers they hit. Only some of those are named on the Jira issue."""
    defects = {}
    for product, faults in names.DEFECTS.items():
        for index, fault in enumerate(faults):
            defect, hit = _defect(seed, product, index, fault, customers, restricted=False)
            defects[defect.key] = (defect, hit)
    for index, (product, fault) in enumerate(names.SECURITY_DEFECTS.items()):
        defect, hit = _defect(seed, product, 90 + index, fault, customers, restricted=True)
        defects[defect.key] = (defect, hit)
    return defects


def _defect(
    seed: int, product: str, index: int, fault: str, customers: tuple[Customer, ...], *, restricted: bool
) -> tuple[Timeline[Issue], list[Customer]]:
    rng = dice(seed, "defect", product, index)
    owners = [c for c in customers if product in c.products]
    weights = [{"content": 1, "restless": 2, "angry": 4}[c.mood] for c in owners]
    hit = list({c.key: c for c in rng.choices(owners, weights, k=rng.randint(2, 7))}.values())
    number = 301 + index * 11 + rng.randrange(10)
    named = tuple(sorted(label_of(c) for c in hit if rng.random() < 0.5))
    created = between(rng, NOW.date() - timedelta(days=400), CLOSING.date() - timedelta(days=20))
    if restricted:
        created = NOW.date() - timedelta(days=rng.randint(12, 40))
    issue = Issue(
        key=issue_key(product, number),
        number=number,
        product=product,
        kind="Bug",
        summary=fault,
        description=f"{fault}. Found in {names.PRODUCTS[product]}, reported by customers.",
        priority="Highest" if restricted else rng.choices(("Highest", "High", "Medium", "Low"), (2, 4, 4, 1))[0],
        status="To Do",
        resolution=None,
        fix_version=None,
        customer_labels=named,
        restricted=restricted,
    )
    versions = [Version(moment(rng, created), issue)]
    fixed = workday(created + timedelta(days=rng.randint(25, 260)))
    planned = next((name for name, day in PLAN.items() if day >= fixed), "2027.2")
    working = replace(issue, status="In Progress", fix_version=planned)
    versions.append(Version(moment(rng, workday(created + timedelta(days=rng.randint(4, 20)))), working))
    if fixed <= CLOSING.date():
        versions.append(Version(moment(rng, fixed), replace(working, status="Done", resolution="Done")))
    return Timeline(issue.key, tuple(v for v in versions if v.at <= CLOSING)), hit


def build_companies(seed: int, customers: tuple[Customer, ...]) -> tuple[Timeline[Company], ...]:
    """The customer list of the support desk, typed in by hand."""
    companies = []
    for index, customer in enumerate(customers):
        rng = dice(seed, "company", customer.key)
        company = Company(
            sys_id=sys_id(seed, "company", customer.key),
            customer=customer,
            number=f"ACCT{10001 + index:07d}",
            name=as_typed(rng, customer.name, customer.legal_name),
            website=f"www.{customer.domain}" if rng.random() < 0.6 else None,
        )
        created = moment(rng, between(rng, OPENING.date(), OPENING.date() + timedelta(days=90)))
        companies.append(Timeline(company.sys_id, (Version(created, company),)))
    return tuple(companies)


CASES = {"content": (2, 5), "restless": (5, 9), "angry": (9, 14)}
OUTAGES = {"content": (0, 1), "restless": (0, 2), "angry": (2, 4)}
# How long an answer takes, as a multiple of what the contract allows at most.
SLOWNESS = {"content": 0.7, "restless": 1.1, "angry": 1.6}
STATE = {"new": "New", "open": "Open", "waiting": "Awaiting Info", "resolved": "Resolved", "closed": "Closed"}


@dataclass(frozen=True, slots=True)
class Call:
    """A customer calls the support desk: about a defect, with an outage, or with a question."""

    opened: datetime
    rng: random.Random
    contract: Contract
    contact: Contact
    issue: Timeline[Issue] | None = None
    is_outage: bool = False


def build_cases(
    seed: int,
    contracts: tuple[Contract, ...],
    contacts: tuple[Timeline[Contact], ...],
    defects: dict[str, tuple[Timeline[Issue], list[Customer]]],
) -> tuple[Timeline[Case], ...]:
    people: dict[str, list[Contact]] = defaultdict(list)
    for timeline in contacts:
        first = timeline.versions[0].value
        assert first is not None
        people[first.customer.key].append(first)
    calls: list[Call] = []
    for contract in contracts:
        customer = contract.customer
        rng = dice(seed, "cases", customer.key)
        known = [issue for issue, hit in defects.values() if customer in hit]
        for issue in known:
            opened = issue.created_at + timedelta(days=rng.randint(0, 25), minutes=rng.randrange(600))
            calls.append(Call(opened, rng, contract, rng.choice(people[customer.key]), issue))
        for _ in range(rng.randint(*CASES[customer.mood]) - len(known)):
            opened = moment(rng, workday(between(rng, NOW.date() - timedelta(days=420), CLOSING.date())))
            calls.append(Call(opened, rng, contract, rng.choice(people[customer.key])))
        rng = dice(seed, "outages", customer.key)
        for _ in range(rng.randint(*OUTAGES[customer.mood])):
            opened = moment(rng, workday(between(rng, NOW.date() - timedelta(days=300), CLOSING.date())))
            calls.append(Call(opened, rng, contract, rng.choice(people[customer.key]), is_outage=True))
    calls.sort(key=lambda call: call.opened)
    return tuple(_case(20001 + index, call) for index, call in enumerate(calls) if call.opened <= CLOSING)


def _priority(call: Call, defect: Issue | None) -> int:
    if defect:
        return {"Highest": 1, "High": 2, "Medium": 3, "Low": 4}[defect.priority]
    return 1 if call.is_outage else call.rng.choice((3, 4, 4))


def _case(number: int, call: Call) -> Timeline[Case]:
    rng, contract, issue, opened = call.rng, call.contract, call.issue, call.opened
    customer = contract.customer
    defect = issue.versions[0].value if issue else None
    product = defect.product if defect else rng.choice(customer.products)
    priority = _priority(call, defect)
    restricted = bool(defect and defect.restricted)
    subject, description = _wording(rng, customer, product, defect, call.is_outage)
    case = Case(
        number=f"CS{number:07d}",
        customer=customer,
        contact=call.contact,
        product=product,
        release=customer.release,
        priority=priority,
        subject=subject,
        description=description,
        group=Group.SECURITY if restricted else Group.SUPPORT,
        state=STATE["new"],
        opened_at=opened,
        responded_at=None,
        resolved_at=None,
        # The support desk records the Jira issue in a field only part of the time.
        issue_key=defect.key if defect and (restricted or rng.random() < 0.6) else None,
    )
    versions = [Version(opened, case)]
    promised = contract.terms_at(opened.date()).p1_response_hours if priority == 1 else priority * 8
    responded = opened + timedelta(minutes=int(promised * 60 * rng.uniform(0.3, 1.0) * SLOWNESS[customer.mood]))
    case = replace(case, state=STATE["open"], responded_at=responded)
    versions.append(Version(responded, case))
    solved = responded + timedelta(hours=rng.randint(1, 9)) if call.is_outage else _solved_at(rng, responded, issue)
    if solved:
        if rng.random() < 0.3:
            asked = responded + (solved - responded) / 2
            versions.append(Version(asked, replace(case, state=STATE["waiting"])))
        case = replace(case, state=STATE["resolved"], resolved_at=solved)
        versions.append(Version(solved, case))
        versions.append(Version(solved + timedelta(days=7), replace(case, state=STATE["closed"])))
    return Timeline(case.number, tuple(v for v in versions if v.at <= CLOSING))


def _solved_at(rng: random.Random, responded: datetime, issue: Timeline[Issue] | None) -> datetime | None:
    """A question is answered within days; a defect waits for its fix."""
    if issue is None:
        return responded + timedelta(days=rng.randint(1, 9), minutes=rng.randrange(600))
    fixed = next((v.at for v in issue.versions if v.value and v.value.status == "Done"), None)
    if fixed is None:
        return None
    return max(fixed, responded) + timedelta(days=rng.randint(2, 12), minutes=rng.randrange(600))


def _wording(
    rng: random.Random, customer: Customer, product: str, defect: Issue | None, is_outage: bool
) -> tuple[str, str]:
    name = names.PRODUCTS[product]
    if is_outage:
        return OUTAGE[product], f"{OUTAGE[product]}. We run {name} {customer.release}. Please call us back."
    if defect is None:
        return HOW_TO[product].rstrip("?"), f"{HOW_TO[product]} We run {name} {customer.release}."
    subject = defect.summary if rng.random() < 0.5 else f"{name}: {defect.summary[0].lower()}{defect.summary[1:]}"
    impact = rng.choice(
        (
            "This stops our month-end close.",
            "Our agents work around it by hand, about two hours a day.",
            "It affects one team so far.",
            "Our regulator asks about it.",
        )
    )
    mention = f" Your colleague mentioned {defect.key}." if rng.random() < 0.35 else ""
    return (
        subject,
        f"Since the update to {customer.release} we see this: {defect.summary[0].lower()}{defect.summary[1:]}. {impact}{mention}",
    )
