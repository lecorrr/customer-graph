"""The whole way from five systems to the gold tables, compared with what the invented company knows
to be true: once from nothing, and once more after seven weeks of changes."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from difflib import get_close_matches
from pathlib import Path
from typing import Any

import pytest
from evals.questions import questions
from evals.references import unfair
from evals.rehearsal import finds_nothing, knows, rehearse

from customer_graph.documents import Tesseract
from customer_graph.graph import Graphs, publish_graph
from customer_graph.landing import Landing, LocalStore
from customer_graph.pipeline import read_documents
from customer_graph.reading import DocumentReader, RuleFinder, Sites
from customer_graph.tables import Tables
from customer_lakehouse.cli import load, publish
from customer_lakehouse.company import Company
from customer_lakehouse.gold.quality import QualityFailed, check, require
from customer_lakehouse.lake import Lake, local_session
from customer_lakehouse.readers import people_of
from larkmoor.apis import Office
from larkmoor.truth import truth_at
from larkmoor.world import World, WorldSize, build_world
from larkmoor.world.people import group_oid
from larkmoor.world.span import CLOSING, NOW
from tests.conftest import running
from tests.graph.small import WordEmbedder
from tests.powerbi import model_tables
from tests.settled import landed_rows, settle
from tests.sources.connected import ingest

pytestmark = [pytest.mark.spark, pytest.mark.xdist_group("truth")]

SITES = Sites(contracts=frozenset({"Contracts"}), notes=frozenset({"Customer Success"}))
COMPANY = Company("larkmoor.example", ("Contracts", "Customer Success"))
type Rows = dict[str, list[dict[str, Any]]]


@dataclass
class Published:
    """The gold tables at one moment, and what they should say."""

    gold: Rows
    truth: dict[str, Any]
    lake: Lake
    tables: Tables
    read: int

    def customers(self) -> dict[str, str]:
        """Our number of each customer, and the name the truth knows it by."""
        keys = {account: c["key"] for c in self.truth["customers"] for account in c["salesforce"]}
        return {row["customer_id"]: keys[row["origin"].rsplit("/", 1)[1]] for row in self.gold["customers"]}


TABLES = (
    "customers", "contracts", "commitments", "cases", "case_issues", "late_answers", "risk_signals", "documents",
    "nodes", "edges", "opportunities", "access_people",
)  # fmt: skip


class Refresh:
    def __init__(self, root: Path, rules) -> None:
        self.world: World = build_world(size=WorldSize(customers_per_territory=4))
        self.office = Office(self.world)
        self.files, self.tables = root / "files", root / "tables"
        self.rules = rules
        self.lake = Lake(local_session(cores=4), str(self.tables), str(self.files))
        self.landing = Landing(LocalStore(self.files))
        self.reader = DocumentReader(LocalStore(self.files), Tesseract(), RuleFinder())

    def run(self, url: str, now: datetime) -> Published:
        ingest(url, self.files, self.rules, now)
        load(self.lake)
        tables = Tables(str(self.tables))
        report = read_documents(tables, self.landing, self.reader, SITES, COMPANY.own_domain, now)
        assert (report.failed, report.refused) == ([], [])
        publish(self.lake, COMPANY, now)
        gold = {table: tables.read("gold", table).to_pylist() for table in TABLES}
        gold["matches"] = tables.read("silver", "customer_matches").to_pylist()
        return Published(gold, truth_at(self.world, now), self.lake, tables, report.read)


@pytest.fixture(scope="module")
def refreshes(tmp_path_factory, rules) -> dict[str, Published]:
    refresh = Refresh(tmp_path_factory.mktemp("lake"), rules)
    with running(refresh.office) as url:
        first = refresh.run(url, NOW)
        settled = silver_of(refresh.lake)
        assert settled == expected_silver(refresh.files)
        refresh.office.move_to(CLOSING)
        return {"at first": first, "seven weeks later": refresh.run(url, CLOSING)}


def silver_of(lake: Lake) -> set[tuple[str, str]]:
    """Table and key of everything that is not deleted, for the systems with a plain copy in Python."""
    names = {"releases": "jira/release", "issues": "jira/issue", "support_cases": "servicenow/case",
             "accounts": "salesforce/account", "contacts": "salesforce/contact", "files": "microsoft/file"}  # fmt: skip
    return {
        (kind, row.key)
        for table, kind in names.items()
        for row in lake.read("silver", table).where("NOT deleted").select("key").collect()
    }


def expected_silver(files: Path) -> set[tuple[str, str]]:
    kinds = {
        "jira/release",
        "jira/issue",
        "servicenow/case",
        "salesforce/account",
        "salesforce/contact",
        "microsoft/file",
    }
    return {(f"{s}/{e}", key) for s, e, key in settle(landed_rows(files)) if f"{s}/{e}" in kinds}


@pytest.fixture(params=["at first", "seven weeks later"])
def published(request, refreshes) -> Published:
    return refreshes[request.param]


def test_every_account_belongs_to_one_customer(published):
    customers = published.customers()
    assert sorted(customers.values()) == sorted(c["key"] for c in published.truth["customers"])


def test_whatever_names_a_customer_is_tied_to_the_right_one(published):
    """Records of the systems, labels, mail domains, folders, and the names as they were read from paper."""
    known, on_paper = {}, {}
    for customer in published.truth["customers"]:
        here = [customer[name] for name in ("jira_label", "domain", "name")]
        known |= dict.fromkeys([*customer["salesforce"], *customer["servicenow"], *here], customer["key"])
        on_paper[customer["legal_name"]] = customer["key"]
    customers, matches = published.customers(), published.gold["matches"]
    assert {row["system"] for row in matches} == {"salesforce", "servicenow", "jira", "microsoft", "reading"}
    assert len(matches) > 5 * len(customers)
    for row in matches:
        printed = row["system"] == "reading" and get_close_matches(row["key"], on_paper, n=1)[0]
        assert customers[row["customer_id"]] == (on_paper[printed] if printed else known[row["key"]]), row


def test_contracts_say_what_the_papers_and_their_amendments_say(published):
    customers = published.customers()
    found = {
        row["contract_id"]: {
            "customer": customers[row["customer_id"]],
            "ends_on": str(row["ends_on"]),
            "last_notice_day": str(row["last_notice_day"]),
            "uplift_cap_pct": None if row["uplift_cap_pct"] is None else float(row["uplift_cap_pct"]),
            "annual_fee": int(row["annual_fee"]),
            **{
                name: row[name]
                for name in ("notice_days", "p1_response_hours", "renewal_months", "currency", "amendments")
            },
        }
        for row in published.gold["contracts"]
    }
    assert len(found) == 16
    assert found == {c["number"]: {name: c[name] for name in found[c["number"]]} for c in published.truth["contracts"]}


def in_a_sentence(feature: str) -> str:
    """At the start of a sentence a feature has a capital letter that is not part of its name."""
    return feature[:1].lower() + feature[1:]


def test_every_promise_is_found_once_with_its_issue_and_its_state(published):
    customers = published.customers()
    found = sorted(
        (
            customers[row["customer_id"]], row["document_id"].split("/", 1)[1], str(row["due_on"]), row["issue_key"],
            row["status"], not row["is_current"], in_a_sentence(row["feature"]),
        )
        for row in published.gold["commitments"]
    )  # fmt: skip
    names = ("customer", "source", "due", "issue", "status", "replaced")
    expected = [(*(c[name] for name in names), in_a_sentence(c["feature"])) for c in published.truth["commitments"]]
    assert found == sorted(expected)
    assert len(found) > 10


def test_customers_hit_by_a_defect_and_late_answers_are_known(published):
    customers = published.customers()
    by_case = {row["number"]: customers[row["customer_id"]] for row in published.gold["cases"] if row["customer_id"]}
    affected = defaultdict(set)
    for row in published.gold["case_issues"]:
        affected[row["issue_key"]].add(by_case[row["number"]])
    assert {key: sorted(names) for key, names in affected.items()} == published.truth["affected"]
    late = {(row["number"], row["allowed_hours"]) for row in published.gold["late_answers"]}
    assert late == {(row["case"], row["allowed"]) for row in published.truth["late_answers"]}


def test_what_was_concluded_is_for_those_who_may_read_all_it_rests_on(published):
    members = defaultdict(set)
    ids = {group: key for group, key in published.truth["groups"].items()}
    for person in published.truth["staff"]:
        for group in person["group_names"]:
            members[ids[group]].add(person["oid"])
    known = {group: frozenset(people) for group, people in members.items()}
    readers = {(n["label"], n["id"]): people_of(n["readers"], known) for n in published.gold["nodes"]}
    checked = 0
    for edge in published.gold["edges"]:
        start, end = readers[edge["start_label"], edge["start_id"]], readers[edge["end_label"], edge["end_id"]]
        edge_readers = people_of(edge["readers"], known)
        if edge["type"] in ("BASED_ON", "WRITTEN_IN", "RECORDED_IN", "BREACHES", "TO_CASE"):
            assert start <= end, edge
            assert edge_readers <= start | end, edge
            checked += 1
    assert checked > 50


def test_only_what_changed_is_read_again(refreshes):
    first, second = refreshes["at first"].read, refreshes["seven weeks later"].read
    assert first > 100
    assert 0 < second < first / 2


def test_a_broken_rule_stops_the_publication(refreshes):
    """Gold is only worth something if a check can fail. Here two customers get the same number."""
    lake = refreshes["seven weeks later"].lake
    good = lake.spark.table("gold_customers")
    try:
        good.unionAll(good.limit(1)).createOrReplaceTempView("gold_customers")
        with pytest.raises(QualityFailed, match="customers"):
            require(check(lake.spark))
    finally:
        good.createOrReplaceTempView("gold_customers")
    require(check(lake.spark))


def test_reports_show_each_person_the_same_rows_as_the_graph(published):
    """The graph compares reader lists, Power BI looks up who signed in. Both must say the same."""
    people = {(row["access_id"], row["sign_in_name"]) for row in published.gold["access_people"]}
    rows = [(table, row) for table in TABLES for row in published.gold[table] if "readers" in row]
    assert len(rows) > 1000
    for person in build_world(size=WorldSize(customers_per_territory=4)).staff:
        known_as = {person.oid, *map(group_oid, person.groups)}
        wrong = [
            (table, row["access_id"]) for table, row in rows
            if bool(known_as & set(row["readers"])) != ((row["access_id"], person.sign_in_name) in people)
        ]  # fmt: skip
        assert wrong == [], person.name


def test_the_power_bi_model_fits_the_tables(refreshes):
    """Power BI would only notice when somebody opens the report."""
    kinds = {"integer": "int64", "long": "int64", "date": "dateTime", "timestamp": "dateTime"}
    for name, table in model_tables().items():
        rows = refreshes["at first"].lake.read("gold", table.entity)
        there = {column.name: column.dataType.typeName() for column in rows.schema}
        wanted = dict(table.columns.values())
        assert {source: kinds.get(there[source], there[source]) for source in wanted} == wanted, name


@pytest.mark.graph
async def test_whoever_asks_a_question_of_the_evaluation_can_find_the_answer(refreshes, db, tmp_path):
    """And what a question must not reveal is there, for somebody else. Seven weeks later and with
    other customers than the ones the questions were written with."""
    world, tables = build_world(size=WorldSize(customers_per_territory=4)), refreshes["seven weeks later"].tables
    embedder = WordEmbedder()
    publish_graph(db, tables, embedder)
    asked = questions(world, CLOSING)
    assert len({question.category for question in asked}) > 10
    graphs = Graphs(db, embedder)
    assert unfair(asked, graphs, world.staff) == []

    # The same through the assistant with its checks: a model that knows everything passes, and one that
    # finds nothing passes only where there is nothing to find.
    best = await rehearse(graphs, asked, knows(asked), "knows", tmp_path / "best.jsonl")
    assert [(a.question, a.problems, a.refused) for a in best.attempts if not a.passed or a.refused] == []
    none = await rehearse(graphs, asked, finds_nothing, "finds nothing", tmp_path / "none.jsonl")
    assert {a.question for a in none.attempts if a.passed} == {q.id for q in asked if q.nothing}
    assert (len(best.attempts), len(none.attempts)) == (len(asked), len(asked))
