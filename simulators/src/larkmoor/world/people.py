"""Larkmoor's staff, its customers and the people who work there."""

import random
from datetime import timedelta

from larkmoor.world import names
from larkmoor.world.model import (
    SALES_GROUP,
    Contact,
    Customer,
    Group,
    Staff,
    Territory,
    Timeline,
    Version,
)
from larkmoor.world.seeded import between, dice, guid, moment
from larkmoor.world.span import NOW, OPENING

OFFICE = (
    ("Success Manager", Group.SUCCESS, 6),
    ("Support Engineer", Group.SUPPORT, 6),
    ("Software Engineer", Group.ENGINEERING, 6),
    ("Security Engineer", Group.SECURITY, 2),
    ("Legal Counsel", Group.LEGAL, 2),
    ("Revenue Officer", Group.REVENUE, 2),
)


def group_oid(group: Group) -> str:
    return guid("group", group)


def build_staff(seed: int) -> tuple[Staff, ...]:
    rng = dice(seed, "staff")
    firsts = rng.sample(names.FIRST, len(names.FIRST))
    lasts = rng.sample(names.LAST, len(names.LAST))
    posts: list[tuple[str, Territory | None, Group]] = []
    for territory in Territory:
        posts.append(("Sales Director", territory, SALES_GROUP[territory]))
        posts.extend([("Account Executive", territory, SALES_GROUP[territory])] * 3)
    for title, group, count in OFFICE:
        posts.extend([(title, None, group)] * count)
    return tuple(
        Staff(
            guid(seed, "staff", index),
            firsts[index],
            lasts[index],
            title,
            territory,
            (Group.ALL_STAFF, group),
        )
        for index, (title, territory, group) in enumerate(posts)
    )


def in_group(staff: tuple[Staff, ...], group: Group) -> list[Staff]:
    return [person for person in staff if group in person.groups]


def build_customers(seed: int, staff: tuple[Staff, ...], per_territory: int) -> tuple[Customer, ...]:
    """Each territory gets two customers with nearly the same name and two companies of one group:
    the cases a matcher gets wrong."""
    customers: list[Customer] = []
    managers = in_group(staff, Group.SUCCESS)
    for territory in Territory:
        rng = dice(seed, "customers", territory)
        executives = [p for p in in_group(staff, SALES_GROUP[territory]) if p.title == "Account Executive"]
        twin, lookalike = names.LOOKALIKES[territory]
        stems = [s for s in names.STEMS[territory] if s != twin]
        others = rng.sample(stems, per_territory - 3)
        life = names.FORMS[territory][-1]
        spots = [
            (twin, names.FORMS[territory][0], ""),
            (twin, life, "life"),
            (lookalike, names.FORMS[territory][0], ""),
        ]
        spots += [(stem, rng.choice(names.FORMS[territory][:2]), "") for stem in others]
        for stem, (short, legal), branch in spots:
            number = 1000 + len(customers) * 7 + rng.randrange(7)
            slug = stem.lower().replace(" ", "")
            customers.append(
                Customer(
                    key=f"{slug}-{branch}" if branch else slug,
                    number=f"C-{number}",
                    name=f"{stem} {short}",
                    legal_name=f"{stem} {legal}",
                    country=rng.choice(names.COUNTRIES[territory]),
                    territory=territory,
                    domain=f"{slug}-{branch}.example" if branch else f"{slug}.example",
                    tier=rng.choices((1, 2, 3), (2, 4, 6))[0],
                    products=_products(rng),
                    release=rng.choices(("2026.3", "2026.2", "2026.1", "2025.4"), (5, 4, 2, 1))[0],
                    owner=rng.choice(executives),
                    success_manager=managers[len(customers) % len(managers)],
                    mood=rng.choices(("content", "restless", "angry"), (5, 4, 3))[0],
                    parent_key=slug if branch else None,
                )
            )
    return tuple(customers)


def _products(rng: random.Random) -> tuple[str, ...]:
    owned = {"POL"} if rng.random() < 0.8 else {"CLM"}
    owned |= {code for code in names.PRODUCTS if rng.random() < 0.45}
    return tuple(code for code in names.PRODUCTS if code in owned)


def build_contacts(seed: int, customers: tuple[Customer, ...]) -> tuple[Timeline[Contact], ...]:
    people: list[Timeline[Contact]] = []
    for customer in customers:
        rng = dice(seed, "contacts", customer.key)
        count = rng.choice((2, 3, 4))
        firsts, lasts = rng.sample(names.FIRST, count), rng.sample(names.LAST, count)
        for index, title in enumerate(rng.sample(names.CONTACT_TITLES, count)):
            contact = Contact(f"{customer.key}/{index}", customer, firsts[index], lasts[index], title)
            joined = moment(rng, between(rng, OPENING.date(), OPENING.date() + timedelta(days=120)))
            versions = [Version(joined, contact)]
            # The first contact stays: letters and cases need someone to come from.
            if index and rng.random() < 0.15:
                left = between(rng, NOW.date() - timedelta(days=300), NOW.date() - timedelta(days=10))
                gone = Contact(contact.key, customer, contact.first, contact.last, title, left_on=left)
                versions.append(Version(moment(rng, left), gone))
            people.append(Timeline(contact.key, tuple(versions)))
    return tuple(people)
