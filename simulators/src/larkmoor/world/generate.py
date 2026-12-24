"""Builds the whole world from one seed."""

from dataclasses import dataclass

from larkmoor.world.deals import build_accounts, build_contract, build_forecasts, build_opportunities
from larkmoor.world.engineering import (
    build_cases,
    build_companies,
    build_defects,
    build_features,
    build_releases,
)
from larkmoor.world.letters import build_letters
from larkmoor.world.library import closed_files, contract_files, notes_files, release_files
from larkmoor.world.model import World
from larkmoor.world.people import build_contacts, build_customers, build_staff
from larkmoor.world.promises import build_promises
from larkmoor.world.span import CLOSING, OPENING


@dataclass(frozen=True, slots=True)
class WorldSize:
    customers_per_territory: int = 12

    def __post_init__(self) -> None:
        if not 4 <= self.customers_per_territory <= 16:
            raise ValueError("customers_per_territory must be between 4 and 16")


def build_world(seed: int = 7, size: WorldSize | None = None) -> World:
    size = size or WorldSize()
    staff = build_staff(seed)
    customers = build_customers(seed, staff, size.customers_per_territory)
    contacts = build_contacts(seed, customers)
    contracts = tuple(build_contract(seed, index, c) for index, c in enumerate(customers))
    opportunities = build_opportunities(seed, contracts)
    features = build_features(seed, customers)
    defects = build_defects(seed, customers)
    issues = (*features.values(), *(issue for issue, _ in defects.values()))
    releases = build_releases()
    promises = build_promises(seed, customers, features)
    mails, written = build_letters(seed, customers, contacts, promises)
    notes, noted = notes_files(seed, promises, contacts)
    files = [
        *contract_files(seed, staff, contracts),
        *notes,
        *release_files(seed, staff, releases, issues),
        *closed_files(seed, staff, customers),
    ]
    return World(
        seed=seed,
        starts_at=OPENING,
        ends_at=CLOSING,
        staff=staff,
        customers=customers,
        contacts=contacts,
        accounts=build_accounts(seed, customers),
        companies=build_companies(seed, customers),
        opportunities=opportunities,
        contracts=contracts,
        forecasts=build_forecasts(seed, staff, opportunities),
        releases=releases,
        issues=issues,
        cases=build_cases(seed, contracts, contacts, defects),
        mails=mails,
        files=tuple(files),
        commitments=(*written, *noted),
    )
