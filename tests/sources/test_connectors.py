"""The connectors against the simulated systems, over real HTTP."""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from customer_graph.core.directory import AccessRules
from customer_graph.core.records import Record
from customer_graph.landing import Landing, LocalStore
from customer_graph.sources.clari import quarters_around
from larkmoor.apis import Office
from larkmoor.world import World
from larkmoor.world.model import Group, Mail, Timeline
from larkmoor.world.people import group_oid
from larkmoor.world.span import NOW
from tests.conftest import running
from tests.settled import Settled, landed_rows, settle
from tests.sources.connected import apis, ingest, sources

Landed = dict[tuple[str, str, str], Settled]


def of(landed: Landed, system: str, entity: str) -> dict[str, Settled]:
    return {key: row for (found, kind, key), row in landed.items() if (found, kind) == (system, entity)}


@pytest.fixture(scope="module")
def first_load(world: World, rules: AccessRules, tmp_path_factory: pytest.TempPathFactory) -> Landed:
    root = tmp_path_factory.mktemp("landing")
    with running(Office(world)) as url:
        ingest(url, root, rules, NOW)
    return settle(landed_rows(root))


def values[T](timelines: tuple[Timeline[T], ...]) -> list[T]:
    """What exists now."""
    return [v.value for t in timelines if (v := t.at(NOW)) and v.value]


def test_everything_arrives(first_load: Landed, world: World) -> None:
    assert len(of(first_load, "salesforce", "account")) == len(values(world.accounts))
    assert len(of(first_load, "salesforce", "opportunity")) == len(values(world.opportunities))
    assert len(of(first_load, "servicenow", "case")) == len(values(world.cases))
    assert len(of(first_load, "jira", "issue")) == len(values(world.issues))
    assert len(of(first_load, "microsoft", "file")) == len(values(world.files))
    assert len(of(first_load, "clari", "forecast")) > 500


def test_prices_are_for_sales_and_revenue_only(world: World, rules: AccessRules, tmp_path: Path) -> None:
    with running(Office(world)) as url:
        ingest(url, tmp_path, rules, NOW, only="salesforce")
    entries = {
        row["key"]: json.loads(row["body"])["readers"] for row in landed_rows(tmp_path) if row["entity"] == "access"
    }
    success, revenue = group_oid(Group.SUCCESS), group_oid(Group.REVENUE)
    for deal in values(world.opportunities):
        key = f"opportunity/{deal.sf_id}"
        assert {success, revenue} <= set(entries[key])
        prices = set(entries[key.replace("opportunity/", "price/")])
        assert prices == set(entries[key]) - {success}


def test_a_restricted_defect_is_for_the_security_team(first_load: Landed) -> None:
    issues = of(first_load, "jira", "issue").values()
    restricted = [issue for issue in issues if "security" in issue.body]
    assert restricted
    assert all(issue.readers == {group_oid(Group.SECURITY)} for issue in restricted)
    assert all(issue.readers == {group_oid(Group.ALL_STAFF)} for issue in issues if "security" not in issue.body)
    cases = of(first_load, "servicenow", "case").values()
    about_security = [c for c in cases if c.body["assignment_group"]["display_value"] == Group.SECURITY]
    assert about_security
    assert all(case.readers == {group_oid(Group.SECURITY)} for case in about_security)


def test_mail_is_for_the_people_who_have_it(first_load: Landed, world: World) -> None:
    holders = {mail.message_id: {person.oid for person in mail.holders} for mail in values(world.mails)}
    found: dict[str, set[str]] = {}
    for mail in of(first_load, "microsoft", "mail").values():
        assert mail.readers == {mail.body["mailbox"]}
        found.setdefault(mail.body["internetMessageId"], set()).update(mail.readers)
    assert found
    assert all(readers == holders[message] for message, readers in found.items())


def test_mail_between_colleagues_is_never_collected(first_load: Landed, world: World) -> None:
    def outsiders(mail: Mail) -> bool:
        return any(not address.endswith("@larkmoor.example") for _, address in (mail.sender, *mail.to, *mail.cc))

    internal = {mail.message_id for mail in values(world.mails) if not outsiders(mail)}
    collected = {mail.body["internetMessageId"] for mail in of(first_load, "microsoft", "mail").values()}
    assert internal
    assert collected == {mail.message_id for mail in values(world.mails)} - internal


def test_a_file_keeps_the_readers_it_has_in_sharepoint(first_load: Landed) -> None:
    files = of(first_load, "microsoft", "file").values()
    memos = [file for file in files if file.body["site"] == "Legal"]
    contracts = [file for file in files if file.body["site"] == "Contracts"]
    assert all(file.readers == {group_oid(Group.LEGAL)} for file in memos)
    # Three groups, and the success manager by name.
    assert all(len(file.readers) == 4 for file in contracts)


@pytest.mark.parametrize("system", ["salesforce", "clari", "jira", "servicenow", "microsoft"])
def test_loading_in_steps_ends_where_loading_at_once_does(
    system: str, world: World, rules: AccessRules, tmp_path: Path
) -> None:
    """The point of incremental loading, with refusals and failures on the way."""
    office = Office(world, now=NOW - timedelta(days=200), throttle_every=11, fail_every=17)
    pauses = (
        timedelta(0),
        timedelta(days=160),
        timedelta(days=39, hours=21),
        timedelta(hours=3),
        timedelta(days=21),
    )
    with running(office) as url:
        for pause in pauses:
            office.move_to(office.now + pause)
            ingest(url, tmp_path / "steps", rules, office.now, only=system)
        ingest(url, tmp_path / "once", rules, office.now, only=system)
    steps, once = (settle(landed_rows(tmp_path / name)) for name in ("steps", "once"))
    if system == "clari":
        # Only three quarters are asked for at a time, so older ones remain from earlier steps.
        steps = {name: row for name, row in steps.items() if name in once}
    assert set(steps) == set(once)
    assert {name: row.readers for name, row in steps.items()} == {name: row.readers for name, row in once.items()}
    assert all(_same(steps[name], once[name]) for name in once)


def _same(one: Settled, other: Settled) -> bool:
    """Two things may differ: a release turns from planned to released without a change to the
    issues that name it, and Graph marks a file whose permissions changed since the last call."""
    ignored = {"fixVersions", "@microsoft.graph.sharedChanged"}
    return {k: v for k, v in one.body.items() if k not in ignored} == {
        k: v for k, v in other.body.items() if k not in ignored
    }


def test_a_second_run_fetches_only_news(world: World, rules: AccessRules, tmp_path: Path) -> None:
    with running(Office(world)) as url:
        ingest(url, tmp_path, rules, NOW)
        before = len(landed_rows(tmp_path))
        ingest(url, tmp_path, rules, NOW + timedelta(minutes=1))
    news = [(row["system"], row["entity"]) for row in landed_rows(tmp_path)[before:]]
    assert not {("microsoft", "mail"), ("microsoft", "file")} & set(news)
    # The last moment is read again on purpose; more than a handful would mean the cursor is lost.
    assert sum(entity in ("issue", "case", "opportunity", "account", "contact") for _, entity in news) <= 8


def test_a_case_that_changes_while_we_read_is_not_skipped(world: World, rules: AccessRules, tmp_path: Path) -> None:
    """After most of the first page the clock moves on, and cases from it move to the end of the list."""
    office = Office(world)
    records: list[Record] = []
    with running(office) as url, apis(url) as connected:
        _, found = sources(connected, Landing(LocalStore(tmp_path)), rules, office.now)
        servicenow = next(source for source in found if source.system == "servicenow")
        for record in servicenow.fetch({}, office.now):
            records.append(record)
            if len(records) == 200:
                office.now = NOW + timedelta(days=14)
    seen = {record.key for record in records if record.entity == "case"}
    existing = next(record for record in records if (record.entity, record.key) == ("present", "case"))
    assert set(existing.body["keys"]) == seen


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 1, 1), ("2025_Q4", "2026_Q1", "2026_Q2")),
        (date(2026, 12, 31), ("2026_Q3", "2026_Q4", "2027_Q1")),
        (date(2026, 6, 30), ("2026_Q1", "2026_Q2", "2026_Q3")),
    ],
)
def test_quarters_cross_the_year(day: date, expected: tuple[str, str, str]) -> None:
    assert quarters_around(day) == expected


def test_a_landed_line_says_what_it_is(world: World, rules: AccessRules, tmp_path: Path) -> None:
    with running(Office(world)) as url:
        ingest(url, tmp_path, rules, NOW, only="jira")
    row = next(row for row in landed_rows(tmp_path) if row["entity"] == "issue")
    assert set(row) == {"system", "entity", "key", "changed_at", "access", "deleted", "body"}
    assert datetime.fromisoformat(row["changed_at"]).utcoffset() == timedelta(0)
    assert json.loads(row["body"])["key"] == row["key"]
