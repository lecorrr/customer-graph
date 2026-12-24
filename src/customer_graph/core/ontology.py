"""What the graph knows: kinds of things, their properties, and how they are connected.

The query guard refuses whatever is not listed here, and the assistant is shown exactly this list.
Every node also has ``id`` and ``readers``; nobody can ask for the second. Days are text in the form
2026-12-31, moments in the form 2026-12-31T09:30:00Z, so that they compare and sort as text."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NodeType:
    meaning: str
    # The property and what it says.
    properties: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class EdgeType:
    start: str
    end: str
    meaning: str


NODES: Mapping[str, NodeType] = {
    "Customer": NodeType(
        "a company that uses our software",
        {
            "id": "number of the customer, such as C-1100",
            "name": "name in Salesforce",
            "country": "country",
            "tier": "1 is the most important, 3 the least",
            "website": "address of the website",
            "customer_since": "day",
            "origin": "record in the source system",
        },
    ),
    "Person": NodeType(
        "one of our own employees",
        {"id": "Entra id", "name": "name", "email": "address", "title": "job title"},
    ),
    "Contact": NodeType(
        "a person who works at a customer",
        {
            "id": "Salesforce id",
            "name": "name",
            "title": "job title",
            "email": "address",
            "left_on": "day the person left the customer, empty if still there",
            "origin": "record in the source system",
        },
    ),
    "Product": NodeType("one of our products", {"id": "short code, such as POL", "name": "name"}),
    "Release": NodeType(
        "a version of a product",
        {
            "id": "product code and version, such as 'POL 2026.4'",
            "name": "version, such as 2026.4",
            "is_released": "yes/no",
            "release_date": "day it came out or is planned to",
        },
    ),
    "Issue": NodeType(
        "a feature or a defect in Jira",
        {
            "id": "key, such as POL-1042",
            "kind": "'New Feature' or 'Bug'",
            "summary": "one line",
            "priority": "Highest, High, Medium or Low",
            "status": "To Do, In Progress or Done",
            "is_done": "yes/no",
            "created_at": "moment",
            "origin": "record in the source system",
        },
    ),
    "Opportunity": NodeType(
        "a deal in Salesforce, most often a renewal",
        {
            "id": "Salesforce id",
            "name": "name",
            "kind": "'Renewal', 'New business' or 'Expansion'",
            "stage": "stage",
            "close_date": "day the deal is expected to close",
            "first_close_date": "the close date it started with",
            "times_moved": "how often the close date was moved back",
            "forecast_category": "category in the forecast",
            "next_step": "next step in the words of the owner",
            "is_open": "yes/no",
            "is_won": "yes/no",
            "origin": "record in the source system",
        },
    ),
    "Price": NodeType(
        "the amount of a deal; few people may see it",
        {"id": "id of the opportunity", "amount": "amount", "currency": "three-letter code"},
    ),
    "Forecast": NodeType(
        "a number an account executive submitted in Clari",
        {
            "id": "key",
            "quarter": "such as 2026_Q4",
            "kind": "kind of number",
            "amount": "amount",
            "currency": "three-letter code",
            "submitted_at": "moment",
            "is_latest": "yes/no: false for a number that was replaced later",
        },
    ),
    "Contract": NodeType(
        "what is agreed with a customer today, amendments included",
        {
            "id": "number of the contract, such as LM-2024-1100",
            "signed_on": "day",
            "starts_on": "day",
            "ends_on": "last day of the current term",
            "notice_days": "days before the end by which a notice must arrive",
            "last_notice_day": "last day on which a notice still counts",
            "renewal_months": "length of the next term",
            "uplift_cap_pct": "highest rise of the annual fee at a renewal, in percent",
            "p1_response_hours": "hours within which a case of priority 1 must be answered",
            "annual_fee": "amount",
            "currency": "three-letter code",
            "amendments": "number of amendments",
        },
    ),
    "Case": NodeType(
        "a support case in ServiceNow",
        {
            "id": "number, such as CS0020058",
            "subject": "one line",
            "priority": "1 is the most urgent, 4 the least",
            "state": "New, Open, Awaiting Info, Resolved or Closed",
            "team": "team that works on it",
            "release": "version the customer runs",
            "opened_at": "moment",
            "responded_at": "moment of the first answer",
            "resolved_at": "moment, empty while open",
            "is_open": "yes/no",
            "response_hours": "hours until the first answer",
            "origin": "record in the source system",
        },
    ),
    "LateAnswer": NodeType(
        "a case of priority 1 that was answered later than the contract allowed at that time",
        {
            "id": "number of the case",
            "opened_at": "moment",
            "allowed_hours": "what the contract allowed on that day",
            "response_hours": "hours until the first answer, or until now while it waits",
            "is_waiting": "yes/no: still without an answer",
        },
    ),
    "Commitment": NodeType(
        "a promise one of our people made to a customer in an e-mail or a meeting",
        {
            "id": "key",
            "feature": "what was promised",
            "due_on": "day it was promised for",
            "made_on": "day",
            "made_by": "name of the person who promised it",
            "status": "kept, late, broken, 'at risk', 'on track', or 'no work item' if nothing in Jira matches",
            "delivery_on": "day of the release that brings it",
            "is_current": "yes/no: false if a later promise replaced it",
            "quote": "the words of the promise",
        },
    ),
    "Document": NodeType(
        "a file in SharePoint or an e-mail exchanged with a customer",
        {
            "id": "id",
            "title": "file name or subject",
            "kind": "contract, amendment, 'meeting notes', 'release notes', e-mail or file",
            "happened_at": "moment it was sent or last changed",
            "author": "name",
            "url": "address in SharePoint",
            "by_ocr": "yes/no: read from a scan",
            "confidence": "how sure the OCR was, from 0 to 1",
        },
    ),
    "RiskSignal": NodeType(
        "a reason to worry about a renewal; the points of all signals add up to a customer's risk",
        {
            "id": "key",
            "kind": "kind",
            "points": "weight, from 10 to 30",
            "text": "the reason in one sentence",
            "since": "day",
        },
    ),
}

EDGES: Mapping[str, EdgeType] = {
    "PART_OF": EdgeType("Customer", "Customer", "belongs to a parent company"),
    "OWNS": EdgeType("Person", "Customer", "is the account executive of"),
    "LOOKS_AFTER": EdgeType("Person", "Customer", "is the success manager of"),
    "WORKS_AT": EdgeType("Contact", "Customer", "works or worked at"),
    "OF_PRODUCT": EdgeType("Release", "Product", "is a version of"),
    "ABOUT": EdgeType("Issue", "Product", "is about"),
    "FIXED_IN": EdgeType("Issue", "Release", "comes with, or is planned for"),
    "WANTED_BY": EdgeType("Issue", "Customer", "names a customer who waits for it"),
    "FOR_CUSTOMER": EdgeType("Opportunity", "Customer", "is a deal with"),
    "PRICED_AT": EdgeType("Opportunity", "Price", "is worth"),
    "SUBMITTED_BY": EdgeType("Forecast", "Person", "was submitted by"),
    "WITH_CUSTOMER": EdgeType("Contract", "Customer", "was signed with"),
    "COVERS": EdgeType("Contract", "Product", "includes"),
    "WRITTEN_IN": EdgeType("Contract", "Document", "is written in"),
    "RAISED_BY": EdgeType("Case", "Customer", "was raised by"),
    "CONCERNS": EdgeType("Case", "Product", "is about"),
    "CAUSED_BY": EdgeType("Case", "Issue", "comes from a defect"),
    "TO_CASE": EdgeType("LateAnswer", "Case", "is the late answer to"),
    "BREACHES": EdgeType("LateAnswer", "Contract", "breaks a term of"),
    "MADE_TO": EdgeType("Commitment", "Customer", "was made to"),
    "DELIVERED_BY": EdgeType("Commitment", "Issue", "is kept by finishing"),
    "RECORDED_IN": EdgeType("Commitment", "Document", "was made in"),
    "REPLACES": EdgeType("Commitment", "Commitment", "moves the date of an earlier promise"),
    "ABOUT_CUSTOMER": EdgeType("Document", "Customer", "concerns or was exchanged with"),
    "THREATENS": EdgeType("RiskSignal", "Customer", "is a worry about"),
}
# A signal is based on a record of one of several kinds, so this type has no single end.
BASED_ON_ENDS = ("Opportunity", "Case", "Commitment", "Document", "Contact", "Contract")


def ends_of(kind: str) -> list[tuple[str, str]]:
    """The pairs of labels an edge of this type connects. Empty for an unknown type."""
    if kind == "BASED_ON":
        return [("RiskSignal", end) for end in BASED_ON_ENDS]
    edge = EDGES.get(kind)
    return [(edge.start, edge.end)] if edge else []


def as_text() -> str:
    """The list as the assistant gets it."""
    lines = ["Nodes:"]
    for label, node in NODES.items():
        lines.append(f"(:{label}) {node.meaning}")
        lines += [f"  {name}: {meaning}" for name, meaning in node.properties.items()]
    lines.append("Edges:")
    lines += [f"(:{e.start})-[:{kind}]->(:{e.end}) {e.meaning}" for kind, e in EDGES.items()]
    lines.append(f"(:RiskSignal)-[:BASED_ON]->(one of {', '.join(BASED_ON_ENDS)}) rests on this record")
    return "\n".join(lines)
