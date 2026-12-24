"""Contracts, the accounts and opportunities in the CRM, and what sales forecasts."""

import random
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta

from larkmoor.world import names
from larkmoor.world.model import (
    Account,
    Amendment,
    Contract,
    Customer,
    Forecast,
    Opportunity,
    Staff,
    Terms,
    Timeline,
    Version,
)
from larkmoor.world.seeded import between, dice, moment, salesforce_id, workday
from larkmoor.world.span import CLOSING, NOW, OPENING
from larkmoor.world.spelling import as_typed

ANNUAL_FEE = {1: (600, 1400), 2: (250, 600), 3: (80, 250)}
CLOSED = ("Closed Won", "Closed Lost")
FORECAST_CATEGORY = {
    "Discovery": "Pipeline",
    "Proposal": "Best Case",
    "Negotiation": "Commit",
    "Closed Won": "Closed",
    "Closed Lost": "Omitted",
}
NEXT_STEP = {
    "Discovery": "Book the renewal review with the customer",
    "Proposal": "Send the revised price list",
    "Negotiation": "Legal to answer the comments on the liability clause",
}


def add_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, 28))


def build_contract(seed: int, index: int, customer: Customer) -> Contract:
    rng = dice(seed, "contract", customer.key)
    soon = rng.random() < 0.55
    today = NOW.date()
    days_left = rng.randint(25, 270) if soon else rng.randint(270, 900)
    ends_on = today + timedelta(days=days_left)
    # Every contract has been running for some months, whatever time it has left.
    months = 36 if days_left > 600 else rng.choice((24, 36))
    starts_on = add_months(ends_on, -months) + timedelta(days=1)
    low, high = ANNUAL_FEE[customer.tier]
    return Contract(
        number=f"LM-{starts_on.year}-{1100 + index * 3}",
        customer=customer,
        starts_on=starts_on,
        signed_on=workday(starts_on - timedelta(days=rng.randint(12, 40))),
        annual_fee=rng.randint(low, high) * 1000,
        currency=names.CURRENCY[customer.territory],
        original=Terms(
            ends_on=ends_on,
            notice_days=rng.choice((60, 90, 90, 120, 180)),
            renewal_months=rng.choice((12, 12, 24)),
            uplift_cap_pct=rng.choice((3.0, 4.0, 5.0, 5.5, 7.0)),
            p1_response_hours=rng.choice((2, 4, 4, 8)),
        ),
        amendments=_amendments(rng, starts_on),
        scanned=rng.random() < 0.4,
    )


def _amendments(rng: random.Random, starts_on: date) -> tuple[Amendment, ...]:
    count = rng.choices((0, 1, 2), (52, 36, 12))[0]
    earliest = starts_on + timedelta(days=60)
    days = sorted(workday(between(rng, earliest, CLOSING.date() - timedelta(days=5))) for _ in range(count))
    amendments = []
    for number, signed_on in enumerate(days, start=1):
        change = rng.choice(("notice", "cap", "response", "notice+cap"))
        amendments.append(
            Amendment(
                number=number,
                signed_on=signed_on,
                notice_days=rng.choice((30, 45, 120, 150)) if "notice" in change else None,
                uplift_cap_pct=rng.choice((2.0, 2.5, 3.5, 6.0)) if "cap" in change else None,
                p1_response_hours=rng.choice((1, 3)) if change == "response" else None,
            )
        )
    return tuple(amendments)


def build_accounts(seed: int, customers: tuple[Customer, ...]) -> tuple[Timeline[Account], ...]:
    """Every customer once, and some a second time: entered again by someone who did not search."""
    accounts = []
    for customer in customers:
        rng = dice(seed, "account", customer.key)
        first = Account(
            sf_id=salesforce_id("001", seed, customer.key),
            customer=customer,
            name=customer.name if rng.random() < 0.7 else customer.legal_name,
            number=customer.number,
            website=f"https://www.{customer.domain}" if rng.random() < 0.85 else None,
        )
        created = moment(rng, between(rng, OPENING.date(), OPENING.date() + timedelta(days=60)))
        accounts.append(Timeline(first.sf_id, (Version(created, first),)))
        if rng.random() < 0.15:
            again = Account(
                sf_id=salesforce_id("001", seed, customer.key, "again"),
                customer=customer,
                name=as_typed(rng, customer.name, customer.legal_name),
                number=None,
                website=customer.domain if rng.random() < 0.5 else None,
            )
            later = moment(rng, between(rng, created.date() + timedelta(days=90), NOW.date()))
            accounts.append(Timeline(again.sf_id, (Version(later, again),)))
    return tuple(accounts)


def build_opportunities(seed: int, contracts: tuple[Contract, ...]) -> tuple[Timeline[Opportunity], ...]:
    timelines = []
    for contract in contracts:
        rng = dice(seed, "opportunity", contract.customer.key)
        timelines.append(_first_deal(seed, rng, contract))
        renewal = _renewal(seed, rng, contract)
        if renewal:
            timelines.append(renewal)
        if rng.random() < 0.45:
            timelines.append(_expansion(seed, rng, contract))
        if rng.random() < 0.08:
            timelines.append(_entered_twice(seed, rng, timelines[-1]))
    return tuple(timelines)


def _opportunity(seed: int, contract: Contract, kind: str, stage: str, amount: int, close: date) -> Opportunity:
    customer = contract.customer
    return Opportunity(
        sf_id=salesforce_id("006", seed, customer.key, kind),
        name=f"{customer.name} - {kind} {close.year}",
        customer=customer,
        kind=kind,
        owner=customer.owner,
        stage=stage,
        amount=round(amount, -2),
        currency=contract.currency,
        close_date=close,
        forecast_category=FORECAST_CATEGORY[stage],
        next_step=NEXT_STEP.get(stage),
    )


def _first_deal(seed: int, rng: random.Random, contract: Contract) -> Timeline[Opportunity]:
    won = _opportunity(seed, contract, "New business", "Closed Won", contract.annual_fee, contract.signed_on)
    return Timeline(won.sf_id, (Version(moment(rng, contract.signed_on), won),))


def _renewal(seed: int, rng: random.Random, contract: Contract) -> Timeline[Opportunity] | None:
    """Opens eight months before the contract ends. Unhappy customers let the close date slip."""
    ends_on = contract.original.ends_on
    if ends_on - timedelta(days=240) > CLOSING.date():
        return None
    mood = contract.customer.mood
    asked = int(contract.annual_fee * (1 + contract.original.uplift_cap_pct / 100))
    deal = _opportunity(seed, contract, "Renewal", "Discovery", asked, workday(ends_on - timedelta(days=30)))
    changes = [(150, _to_stage("Proposal")), (80 if mood == "content" else 50, _to_stage("Negotiation"))]
    slips = {"content": 0, "restless": rng.randint(1, 2), "angry": rng.randint(2, 3)}[mood]
    discount = 0.95 if mood == "angry" else 1.0
    changes += [(130 - 30 * number, _slips(rng.randint(10, 24), discount)) for number in range(slips)]
    if mood == "content":
        changes.append((32, _to_stage("Closed Won")))
    steps = [(240, deal)]
    for days_left, change in sorted(changes, key=lambda step: -step[0]):
        deal = change(deal)
        steps.append((days_left, deal))
    dated = [(workday(ends_on - timedelta(days=left)), step) for left, step in steps]
    versions = tuple(Version(moment(rng, day), step) for day, step in dated if day <= CLOSING.date())
    return Timeline(deal.sf_id, _in_order(versions))


def _to_stage(stage: str) -> Callable[[Opportunity], Opportunity]:
    def change(deal: Opportunity) -> Opportunity:
        category = FORECAST_CATEGORY[stage]
        return replace(deal, stage=stage, forecast_category=category, next_step=NEXT_STEP.get(stage))

    return change


def _slips(days: int, discount: float) -> Callable[[Opportunity], Opportunity]:
    def change(deal: Opportunity) -> Opportunity:
        later = workday(deal.close_date + timedelta(days=days))
        return replace(deal, close_date=later, amount=round(int(deal.amount * discount), -2))

    return change


def _expansion(seed: int, rng: random.Random, contract: Contract) -> Timeline[Opportunity]:
    missing = [code for code in names.PRODUCTS if code not in contract.customer.products]
    kind = f"Add {names.PRODUCTS[rng.choice(missing)]}" if missing else "Add user licences"
    opened = between(rng, NOW.date() - timedelta(days=220), CLOSING.date() - timedelta(days=5))
    close = workday(opened + timedelta(days=rng.randint(90, 200)))
    amount = int(contract.annual_fee * rng.uniform(0.15, 0.4))
    stages = ["Discovery", "Proposal", "Negotiation", rng.choice(CLOSED)][: rng.randint(1, 4)]
    versions = []
    for number, stage in enumerate(stages):
        day = workday(opened + timedelta(days=35 * number))
        if day <= CLOSING.date():
            deal = _opportunity(seed, contract, kind, stage, amount, close)
            versions.append(Version(moment(rng, day), deal))
    return Timeline(versions[0].value.sf_id if versions[0].value else "", _in_order(tuple(versions)))


def _entered_twice(seed: int, rng: random.Random, original: Timeline[Opportunity]) -> Timeline[Opportunity]:
    """A copy made by mistake and deleted a few days later."""
    first = original.versions[-1]
    assert first.value is not None
    twin = replace(first.value, sf_id=salesforce_id("006", seed, first.value.sf_id, "twin"))
    removed = first.at + timedelta(days=rng.randint(1, 6), minutes=rng.randrange(400))
    return Timeline(twin.sf_id, (Version(first.at + timedelta(minutes=4), twin), Version(removed, None)))


def _in_order(versions: tuple[Version[Opportunity], ...]) -> tuple[Version[Opportunity], ...]:
    return tuple(sorted(versions, key=lambda version: version.at))


def quarter_of(day: date) -> str:
    return f"{day.year}_Q{(day.month - 1) // 3 + 1}"


def build_forecasts(
    seed: int, staff: tuple[Staff, ...], opportunities: tuple[Timeline[Opportunity], ...]
) -> tuple[Forecast, ...]:
    """Every Monday each account executive submits a commit and a best case for this quarter and
    the next. Each has a habit of being too hopeful or too careful."""
    forecasts = []
    for person in staff:
        if person.title != "Account Executive":
            continue
        rng = dice(seed, "forecast", person.oid)
        habit = rng.uniform(0.85, 1.25)
        monday = datetime(2026, 7, 6, 9, tzinfo=NOW.tzinfo)
        while monday <= CLOSING:
            submitted = monday + timedelta(minutes=rng.randrange(300))
            forecasts += _submissions(person, submitted, habit * rng.uniform(0.97, 1.03), opportunities)
            monday += timedelta(days=7)
    return tuple(sorted(forecasts, key=lambda f: (f.submitted_at, f.staff.oid, f.quarter, f.kind)))


def _submissions(
    person: Staff, at: datetime, habit: float, opportunities: tuple[Timeline[Opportunity], ...]
) -> list[Forecast]:
    totals: dict[tuple[str, str], float] = defaultdict(float)
    for timeline in opportunities:
        version = timeline.at(at)
        deal = version.value if version else None
        if deal is None or deal.owner is not person or deal.stage == "Closed Lost":
            continue
        quarter = quarter_of(deal.close_date)
        totals[quarter, "best_case"] += deal.amount
        if deal.stage in ("Negotiation", "Closed Won"):
            totals[quarter, "commit"] += deal.amount
    quarters = (quarter_of(at.date()), quarter_of(add_months(at.date(), 3)))
    return [
        Forecast(person, quarter, kind, round(int(totals[quarter, kind] * habit), -3), at)
        for quarter in quarters
        for kind in ("commit", "best_case")
    ]
