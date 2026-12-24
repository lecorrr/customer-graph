"""What the assistant can do: look things up, as the person who asks. Nothing here writes, and
nothing sends anything anywhere, so a document that talks the model into something gains nothing."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from rapidfuzz import fuzz, process, utils

from customer_graph.assistant.evidence import EvidenceLog
from customer_graph.core.cypher import QueryRefused, literal
from customer_graph.graph import GraphFailed, PersonalGraph, UnknownCustomer, customer_brief

PEOPLE = "MATCH (p:{label}) RETURN DISTINCT p.name AS name ORDER BY name"
ALIKE = 70
PASSAGES_AT_ONCE = 12


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FindCustomer(Input):
    name: str = Field(description="Name or part of a name. Spelling mistakes are tolerated.")


class CustomerBrief(Input):
    customer_id: str = Field(description="Id from find_customer, such as C-1100.")


class SearchDocuments(Input):
    text: str = Field(description="What the passage should be about, in English, in a few words or a sentence.")
    customer_id: str | None = Field(description="Only passages about this customer, or null for all customers.")


class ReadDocument(Input):
    document_id: str = Field(description="The value of 'document' from search_documents.")
    start: int = Field(description="Number of the first passage to read, 0 for the beginning.")


class QueryGraph(Input):
    cypher: str = Field(description="One query in the allowed part of Cypher.")


class CountDays(Input):
    start: str = Field(description="A day such as 2026-12-14.")
    end: str = Field(description="A day such as 2027-01-31.")


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    input: type[Input]


TOOLS = (
    Tool(
        "find_customer",
        "Finds customers by name and gives their id, tier, account executive and success manager. "
        "Use it first when a question names a customer, because the other tools need the id.",
        FindCustomer,
    ),
    Tool(
        "customer_brief",
        "Everything important about one customer at once: contract with notice day, open deals with price, "
        "risk signals, open promises, open cases with their defects, contacts, last e-mails. Use it for any "
        "general question about one customer. An empty section means that there is nothing, or nothing this "
        "person may see.",
        CustomerBrief,
    ),
    Tool(
        "query_graph",
        "Asks the knowledge graph with a read-only query. Use it for questions about several customers, for "
        "counts, sums and lists, and for facts the brief does not have. The kinds of nodes, their properties "
        "and the edges are listed in your instructions; nothing else exists. At most 50 rows come back.",
        QueryGraph,
    ),
    Tool(
        "search_documents",
        "Searches the text of contracts, meeting notes, release notes, e-mails, cases and issues by meaning "
        "and by words. Use it for what somebody wrote or agreed, and to find the words behind a fact. It "
        "returns passages, not whole documents.",
        SearchDocuments,
    ),
    Tool(
        "read_document",
        "Reads a document found by search_documents, passage by passage, when the passage alone is not enough.",
        ReadDocument,
    ),
    Tool(
        "count_days",
        "Counts the days between two days. Use it instead of calculating yourself.",
        CountDays,
    ),
)


class ToolFailed(Exception):
    """The call was wrong or found nothing. The message tells the model what to do instead."""


class Toolbox:
    """The tools for one question of one person."""

    def __init__(self, graph: PersonalGraph, evidence: EvidenceLog) -> None:
        self._graph = graph
        self._evidence = evidence
        self._customers: list[dict[str, Any]] | None = None
        self._run: dict[str, Callable[[Any], str]] = {
            "find_customer": self._find_customer,
            "customer_brief": self._customer_brief,
            "query_graph": self._query_graph,
            "search_documents": self._search_documents,
            "read_document": self._read_document,
            "count_days": self._count_days,
        }

    def call(self, name: str, arguments: Mapping[str, Any]) -> str:
        """Runs a tool. Whatever the model did wrong comes back as a ``ToolFailed`` it can read."""
        tool = next((tool for tool in TOOLS if tool.name == name), None)
        if tool is None:
            raise ToolFailed(f"there is no tool {name}")
        try:
            return self._run[name](tool.input.model_validate(arguments))
        except ValidationError as e:
            problems = "; ".join(f"{'.'.join(map(str, error['loc']))}: {error['msg']}" for error in e.errors())
            raise ToolFailed(f"wrong input: {problems}") from e
        except (QueryRefused, GraphFailed, UnknownCustomer) as e:
            raise ToolFailed(str(e)) from e

    def customers(self) -> dict[str, str]:
        """The names of all customers the person may see, by id."""
        return {row["id"]: row["name"] for row in self._all_customers()}

    def people(self) -> set[str]:
        """The names of all colleagues and of the customers' people the person may see."""
        return {
            row["name"]
            for label in ("Person", "Contact")
            for row in self._graph.ask_all(PEOPLE.replace("{label}", label))
        }

    def _find_customer(self, wanted: FindCustomer) -> str:
        names = {row["id"]: row["name"] for row in self._all_customers()}
        found = process.extract(
            wanted.name, names, scorer=fuzz.WRatio, processor=utils.default_process, score_cutoff=ALIKE, limit=5
        )
        if not found:
            raise ToolFailed(f"no customer is called anything like {wanted.name!r}")
        chosen = ", ".join(literal(key) for _, _, key in found)
        rows = self._graph.ask(_customers(where=f" WHERE c.id IN [{chosen}]"))
        return _as_json(customers=self._evidence.add_rows(rows, f"customers called like {wanted.name!r}"))

    def _customer_brief(self, wanted: CustomerBrief) -> str:
        brief = customer_brief(self._graph, wanted.customer_id)
        about = ("Customer", wanted.customer_id)
        sections = {
            name: self._evidence.add_rows(rows, f"brief of {wanted.customer_id}: {name}", about)
            for name, rows in brief.items()
        }
        return _as_json(**sections)

    def _query_graph(self, wanted: QueryGraph) -> str:
        rows = self._graph.ask(wanted.cypher)
        if not rows.values:
            # That nothing was found is a finding too, and an answer has to be able to point at it.
            empty = self._evidence.add_calculation("0 rows; nothing found that this person may see")
            return _as_json(rows={empty: "no rows: nothing matches, or nothing this person may see"})
        answer: dict[str, Any] = {"rows": self._evidence.add_rows(rows, wanted.cypher)}
        if rows.is_cut_off:
            answer["note"] = f"There are more than these {len(rows.values)} rows. Count them, or ask more narrowly."
        return _as_json(**answer)

    def _search_documents(self, wanted: SearchDocuments) -> str:
        found = self._graph.search(wanted.text, wanted.customer_id)
        if not found:
            raise ToolFailed("no passage was found that this person may read")
        return _as_json(passages=[self._evidence.add_passage(passage) for passage in found])

    def _read_document(self, wanted: ReadDocument) -> str:
        found = self._graph.read_document(wanted.document_id, wanted.start, PASSAGES_AT_ONCE)
        if not found:
            raise ToolFailed(f"there is no passage {wanted.start} in {wanted.document_id!r}, or it may not be read")
        return _as_json(passages=[self._evidence.add_passage(passage) for passage in found])

    def _count_days(self, wanted: CountDays) -> str:
        try:
            start, end = date.fromisoformat(wanted.start), date.fromisoformat(wanted.end)
        except ValueError as e:
            raise ToolFailed(f"write days like 2026-12-14: {e}") from e
        days = (end - start).days
        text = f"From {start.isoformat()} to {end.isoformat()} it is {days} days."
        return _as_json(evidence=self._evidence.add_calculation(text), text=text)

    def _all_customers(self) -> list[dict[str, Any]]:
        if self._customers is None:
            self._customers = self._graph.ask_all(_customers())
        return self._customers


def _customers(where: str = "") -> str:
    return (
        f"MATCH (c:Customer){where} OPTIONAL MATCH (o:Person)-[:OWNS]->(c) "
        "OPTIONAL MATCH (m:Person)-[:LOOKS_AFTER]->(c) RETURN c.id AS id, c.name AS name, c.country AS country, "
        "c.tier AS tier, o.name AS account_executive, m.name AS success_manager ORDER BY id"
    )


def _as_json(**values: Any) -> str:
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))
