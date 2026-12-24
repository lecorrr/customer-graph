"""What is really so in the world, for scoring. No simulated system ever shows it."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from larkmoor.world.model import Commitment, Contract, World
from larkmoor.world.people import group_oid


def truth_at(world: World, now: datetime) -> dict[str, Any]:
    today = now.date()
    return {
        "as_of": now.isoformat(),
        "customers": [_customer(world, customer.key, now) for customer in world.customers],
        "contracts": [_contract(contract, today) for contract in world.contracts],
        "commitments": commitments_at(world, now),
        "affected": _affected(world, now),
        "late_answers": _late_answers(world, now),
        "staff": [
            {
                "oid": person.oid, "name": person.name, "email": person.email, "title": person.title,
                "territory": person.territory, "groups": [group_oid(group) for group in person.groups],
                "group_names": list(person.groups),
            }
            for person in world.staff
        ],
        "groups": {group.value: group_oid(group) for person in world.staff for group in person.groups},
    }  # fmt: skip


def _customer(world: World, key: str, now: datetime) -> dict[str, Any]:
    """The customer and every record that stands for it in a source system."""
    customer = next(c for c in world.customers if c.key == key)
    accounts = [t.key for t in world.accounts if t.at(now) and t.versions[0].value.customer.key == key]  # type: ignore[union-attr]
    companies = [t.key for t in world.companies if t.at(now) and t.versions[0].value.customer.key == key]  # type: ignore[union-attr]
    return {
        "key": key,
        "name": customer.name,
        "legal_name": customer.legal_name,
        "territory": customer.territory,
        "domain": customer.domain,
        "salesforce": accounts,
        "servicenow": companies,
        "jira_label": f"cust-{key}",
        "contract": next(c.number for c in world.contracts if c.customer.key == key),
    }


def _contract(contract: Contract, today: date) -> dict[str, Any]:
    terms = contract.terms_at(today)
    return {
        "number": contract.number,
        "customer": contract.customer.key,
        "ends_on": terms.ends_on.isoformat(),
        "notice_days": terms.notice_days,
        "last_notice_day": (terms.ends_on - timedelta(days=terms.notice_days)).isoformat(),
        "uplift_cap_pct": terms.uplift_cap_pct,
        "p1_response_hours": terms.p1_response_hours,
        "renewal_months": terms.renewal_months,
        "annual_fee": contract.annual_fee,
        "currency": contract.currency,
        "scanned": contract.scanned,
        "amendments": sum(a.signed_on <= today for a in contract.amendments),
    }


def commitments_at(world: World, now: datetime) -> list[dict[str, Any]]:
    """Every promise made so far, whether it still stands and what became of it."""
    made = [c for c in world.commitments if c.made_on <= now.date()]
    replaced = {c.replaces for c in made if c.replaces}
    return [{**_commitment(c), "replaced": c.key in replaced, "status": _status(world, c, now)} for c in made]


def _commitment(commitment: Commitment) -> dict[str, Any]:
    return {
        "key": commitment.key,
        "customer": commitment.customer.key,
        "feature": commitment.feature,
        "issue": commitment.issue_key,
        "due": commitment.due.isoformat(),
        "made_on": commitment.made_on.isoformat(),
        "made_by": commitment.made_by.name,
        "source": commitment.source_id,
        "names_issue": commitment.names_issue,
    }


def _status(world: World, commitment: Commitment, now: datetime) -> str:
    """Kept, late, broken, at risk or on track. A feature arrives with its release."""
    timeline = next(issue for issue in world.issues if issue.key == commitment.issue_key)
    version = timeline.at(now)
    issue = version.value if version else None
    assert issue is not None
    release = next((r for r in world.releases if (r.product, r.name) == (issue.product, issue.fix_version)), None)
    shipped = release.released_on if release and issue.status == "Done" else None
    if shipped and shipped <= now.date():
        return "kept" if shipped <= commitment.due else "late"
    if commitment.due < now.date():
        return "broken"
    return "at risk" if release is None or release.planned_on > commitment.due else "on track"


def _late_answers(world: World, now: datetime) -> list[dict[str, Any]]:
    """Urgent cases answered later than the contract allowed on the day they were opened."""
    late = []
    contracts = {contract.customer.key: contract for contract in world.contracts}
    for timeline in world.cases:
        version = timeline.at(now)
        case = version.value if version else None
        if case is None or case.priority != 1:
            continue
        allowed = contracts[case.customer.key].terms_at(case.opened_at.date()).p1_response_hours
        if (case.responded_at or now) - case.opened_at > timedelta(hours=allowed):
            late.append({"case": case.number, "customer": case.customer.key, "allowed": allowed, "group": case.group})
    return late


def _affected(world: World, now: datetime) -> dict[str, list[str]]:
    """Customers with a case that names the defect, in its field or in its text."""
    found: dict[str, set[str]] = defaultdict(set)
    known = {issue.key for issue in world.issues}
    for _, version in ((t.key, t.at(now)) for t in world.cases):
        case = version.value if version else None
        if case is None:
            continue
        named = {word.strip(".,") for word in case.description.split()} & known
        for key in named | ({case.issue_key} if case.issue_key else set()):
            found[key].add(case.customer.key)
    return {key: sorted(customers) for key, customers in sorted(found.items())}
