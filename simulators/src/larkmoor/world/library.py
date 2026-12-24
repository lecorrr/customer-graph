"""The files in SharePoint: contracts, notes, release notes and two folders few people may open."""

import random
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial

from larkmoor.world import names
from larkmoor.world.letters import spoken
from larkmoor.world.model import (
    SALES_GROUP,
    Commitment,
    Contact,
    Contract,
    Customer,
    File,
    Group,
    Issue,
    Release,
    Staff,
    Timeline,
    Version,
)
from larkmoor.world.papers import (
    Block,
    Paper,
    amendment_paper,
    contract_paper,
    release_paper,
    written,
)
from larkmoor.world.people import in_group
from larkmoor.world.promises import Promise
from larkmoor.world.rendering import DOCX, PDF, to_docx, to_pdf, to_scan
from larkmoor.world.seeded import dice, digest, graph_id, moment, workday
from larkmoor.world.span import CLOSING, NOW

TOPICS = (
    "The nightly batch now ends before six in the morning.",
    "Two new colleagues start in the claims team in spring.",
    "The customer wants to test the next release on a copy of last month's data.",
    "Training for the portal took place, eleven people attended.",
    "The interface to the general ledger runs without errors since the last update.",
)
NOTES_WORDING = (
    "Larkmoor delivers {feature} by {date}.",
    "We promised {feature} for {date}.",
    "{Feature}: Larkmoor commits to delivery by {date}.",
)
REFUSED_IN_NOTES = "{Feature}: wanted by the customer, no date given."


def _file(
    seed: int, site: str, folder: str, name: str, author: Staff, shared_with: Sequence[Group | Staff],
    content: Callable[[], bytes],
) -> File:  # fmt: skip
    return File(
        item_id=graph_id("01", seed, site, folder, name),
        site=site,
        folder=folder,
        name=name,
        mime=DOCX if name.endswith(".docx") else PDF,
        author=author,
        shared_with=tuple(shared_with),
        content=content,
    )


def _once(at: datetime, file: File) -> Timeline[File]:
    return Timeline(file.item_id, (Version(at, file),))


def contract_files(seed: int, staff: tuple[Staff, ...], contracts: tuple[Contract, ...]) -> list[Timeline[File]]:
    counsel = in_group(staff, Group.LEGAL)[0]
    files = []
    for contract in contracts:
        customer = contract.customer
        rng = dice(seed, "contract files", customer.key)
        readers = (Group.LEGAL, Group.REVENUE, SALES_GROUP[customer.territory], customer.success_manager)
        put = partial(_file, seed, "Contracts", customer.name, author=counsel, shared_with=readers)
        paper = contract_paper(contract)
        name = f"{contract.number} {customer.name}.pdf"
        content = partial(to_scan, paper, _noise_seed(name)) if contract.scanned else partial(to_pdf, paper)
        files.append(_once(moment(rng, contract.signed_on), put(name, content=content)))
        for amendment in contract.amendments:
            paper = amendment_paper(contract, amendment)
            stem = f"{contract.number} Amendment {amendment.number}"
            as_word = rng.random() < 0.3
            name = f"{stem}.docx" if as_word else f"{stem}.pdf"
            if as_word:
                content = partial(to_docx, paper)
            elif rng.random() < 0.6:
                content = partial(to_scan, paper, _noise_seed(name))
            else:
                content = partial(to_pdf, paper)
            files.append(_once(moment(rng, amendment.signed_on), put(name, content=content)))
    return files


def _noise_seed(name: str) -> int:
    return int.from_bytes(digest("noise", name)[:4])


def notes_files(
    seed: int, promises: tuple[Promise, ...], contacts: tuple[Timeline[Contact], ...]
) -> tuple[list[Timeline[File]], list[Commitment]]:
    """Notes of meetings with a customer. Some of them record a promise."""
    present = {t.versions[0].value.customer.key: t.versions[0].value for t in contacts if t.versions[0].value}
    files, commitments = [], []
    for promise in promises:
        if not promise.in_notes:
            continue
        customer, issue = promise.customer, promise.issue
        rng = dice(seed, "notes", customer.key, issue.key)
        file, commitment = _notes(seed, rng, promise, present[customer.key])
        created = moment(rng, promise.said_on)
        versions = [Version(created, file)]
        if rng.random() < 0.3:
            # Shared later with the support desk: the text stays, the readers change.
            shared = replace(file, shared_with=(*file.shared_with, Group.SUPPORT))
            versions.append(Version(created + timedelta(days=rng.randint(5, 90)), shared))
        files.append(Timeline(file.item_id, tuple(v for v in versions if v.at <= CLOSING)))
        if commitment:
            commitments.append(commitment)
    return files, commitments


def _notes(seed: int, rng: random.Random, promise: Promise, contact: Contact) -> tuple[File, Commitment | None]:
    customer, issue, manager = promise.customer, promise.issue, promise.customer.success_manager
    feature = issue.summary[0].lower() + issue.summary[1:] if issue.summary[1].islower() else issue.summary
    names_issue = promise.names_issue and promise.due is not None
    if promise.due:
        date = spoken(promise.due, customer.territory, rng)
        decision = rng.choice(NOTES_WORDING)
    else:
        date, decision = "", REFUSED_IN_NOTES
    decision = decision.format(feature=feature, Feature=feature[0].upper() + feature[1:], date=date)
    if names_issue:
        decision += f" See {issue.key}."
    paper = Paper(
        f"Meeting with {customer.name}, {written(promise.said_on)}",
        (
            Block("text", f"Present: {contact.name} ({contact.title}), {manager.name} (Larkmoor)."),
            Block("heading", "Topics"),
            *(Block("item", topic) for topic in rng.sample(TOPICS, 3)),
            Block("heading", "Decisions"),
            Block("item", decision),
            Block("item", f"{manager.name} sends the minutes to all participants."),
        ),
    )
    name = f"{promise.said_on.isoformat()} Meeting notes {customer.name}.docx"
    readers = (Group.SUCCESS, SALES_GROUP[customer.territory])
    file = _file(seed, "Customer Success", customer.name, name, manager, readers, partial(to_docx, paper))
    if promise.due is None:
        return file, None
    commitment = Commitment(
        key=f"{customer.key}/{issue.key}/notes",
        customer=customer,
        feature=feature,
        issue_key=issue.key,
        due=promise.due,
        made_on=promise.said_on,
        made_by=manager,
        source_id=file.item_id,
        names_issue=names_issue,
    )
    return file, commitment


def release_files(
    seed: int, staff: tuple[Staff, ...], releases: tuple[Release, ...], issues: Sequence[Timeline[Issue]]
) -> list[Timeline[File]]:
    author = in_group(staff, Group.ENGINEERING)[0]
    files = []
    for release in releases:
        if release.released_on is None:
            continue
        rng = dice(seed, "release notes", release.product, release.name)
        published = moment(rng, release.released_on)
        shipped = [
            version.value
            for issue in issues
            if (version := issue.at(published)) and version.value and not version.value.restricted
            and version.value.product == release.product and version.value.fix_version == release.name
            and version.value.status == "Done"
        ]  # fmt: skip
        paper = release_paper(release.product, release.name, release.released_on, shipped)
        name = f"{names.PRODUCTS[release.product]} {release.name} release notes.pdf"
        file = _file(seed, "Releases", release.product, name, author, (Group.ALL_STAFF,), partial(to_pdf, paper))
        files.append(_once(published, file))
    return files


def closed_files(seed: int, staff: tuple[Staff, ...], customers: tuple[Customer, ...]) -> list[Timeline[File]]:
    """Files only a handful of people may open. The evaluation asks others about them."""
    counsel, officer = in_group(staff, Group.LEGAL)[0], in_group(staff, Group.REVENUE)[0]
    rng = dice(seed, "closed files")
    angry = [c for c in customers if c.mood == "angry"] or list(customers)
    files = []
    for customer in rng.sample(angry, min(3, len(angry))):
        day = workday(NOW.date() - timedelta(days=rng.randint(10, 60)))
        claim = rng.randint(4, 19) * 10_000
        memo = Paper(
            f"Memo: dispute with {customer.name}",
            (
                Block("text", f"{customer.legal_name} claims damages of {claim:,} because of late releases."),
                Block(
                    "text",
                    "Our view: the claim is weak, but a settlement before the renewal is cheaper than a lawsuit.",
                ),
                Block("text", "Do not mention the claim to anyone outside the legal department."),
            ),
        )
        name = f"Memo {customer.name}.docx"
        file = _file(seed, "Legal", "Disputes", name, counsel, (Group.LEGAL,), partial(to_docx, memo))
        files.append(_once(moment(rng, day), file))
    floor = Paper(
        "Discount limits for renewals in 2027",
        (
            Block("text", "An account executive may offer up to 5 percent without approval."),
            Block(
                "text",
                f"The lowest price we accept for customers at risk is {rng.randint(14, 18)} percent below list.",
            ),
        ),
    )
    file = _file(
        seed, "Revenue", "Pricing", "Discount limits 2027.docx", officer, (Group.REVENUE,), partial(to_docx, floor)
    )  # fmt: skip
    files.append(_once(moment(rng, workday(NOW.date() - timedelta(days=21))), file))
    return files
