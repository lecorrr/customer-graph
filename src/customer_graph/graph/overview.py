"""What the page shows without a model: the list of customers, and the surroundings of one."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from customer_graph.core.cypher import literal
from customer_graph.graph.personal import PersonalGraph

CUSTOMERS = """
MATCH (c:Customer) OPTIONAL MATCH (r:RiskSignal)-[:THREATENS]->(c)
RETURN c.id AS id, c.name AS name, c.country AS country, c.tier AS tier, sum(r.points) AS risk_points
ORDER BY risk_points DESC, name"""
RENEWALS = """
MATCH (o:Opportunity)-[:FOR_CUSTOMER]->(c:Customer) WHERE o.is_open AND o.kind = 'Renewal'
RETURN c.id AS id, min(o.close_date) AS renewal ORDER BY id"""
NOTICE_DAYS = """
MATCH (k:Contract)-[:WITH_CUSTOMER]->(c:Customer) RETURN c.id AS id, min(k.last_notice_day) AS last_notice_day
ORDER BY id"""


def customer_list(graph: PersonalGraph) -> list[dict[str, Any]]:
    """All customers the person may see, those with the most to worry about first."""
    renewals = {row["id"]: row["renewal"] for row in graph.ask_all(RENEWALS)}
    notice = {row["id"]: row["last_notice_day"] for row in graph.ask_all(NOTICE_DAYS)}
    return [
        row | {"renewal": renewals.get(row["id"]), "last_notice_day": notice.get(row["id"])}
        for row in graph.ask_all(CUSTOMERS)
    ]


@dataclass(frozen=True, slots=True)
class PictureNode:
    id: str
    label: str
    title: str


@dataclass(frozen=True, slots=True)
class PictureEdge:
    source: str
    target: str
    kind: str


# Each query gives pairs: the id and title of a node, the edge, and the node it leads to.
# {customer} is replaced by the customer's id.
AROUND: Mapping[tuple[str, str, str], str] = {
    ("Contract", "WITH_CUSTOMER", "Customer"): """
        MATCH (a:Contract)-[:WITH_CUSTOMER]->(b:Customer {id: {customer}})
        RETURN a.id, a.id, b.id, b.name ORDER BY a.id LIMIT 3""",
    ("Opportunity", "FOR_CUSTOMER", "Customer"): """
        MATCH (a:Opportunity)-[:FOR_CUSTOMER]->(b:Customer {id: {customer}}) WHERE a.is_open
        RETURN a.id, a.name, b.id, b.name ORDER BY a.close_date LIMIT 4""",
    ("Commitment", "MADE_TO", "Customer"): """
        MATCH (a:Commitment)-[:MADE_TO]->(b:Customer {id: {customer}}) WHERE a.is_current AND a.status <> 'kept'
        RETURN a.id, a.feature, b.id, b.name ORDER BY a.due_on LIMIT 5""",
    ("Case", "RAISED_BY", "Customer"): """
        MATCH (a:Case)-[:RAISED_BY]->(b:Customer {id: {customer}}) WHERE a.is_open
        RETURN a.id, a.id, b.id, b.name ORDER BY a.priority, a.opened_at LIMIT 6""",
    ("RiskSignal", "THREATENS", "Customer"): """
        MATCH (a:RiskSignal)-[:THREATENS]->(b:Customer {id: {customer}})
        RETURN a.id, a.kind, b.id, b.name ORDER BY a.points DESC LIMIT 5""",
    ("Contact", "WORKS_AT", "Customer"): """
        MATCH (a:Contact)-[:WORKS_AT]->(b:Customer {id: {customer}}) WHERE a.left_on IS NULL
        RETURN a.id, a.name, b.id, b.name ORDER BY a.name LIMIT 3""",
    ("Commitment", "DELIVERED_BY", "Issue"): """
        MATCH (a:Commitment)-[:DELIVERED_BY]->(b:Issue), (a)-[:MADE_TO]->(c:Customer {id: {customer}})
        WHERE a.is_current AND a.status <> 'kept' RETURN a.id, a.feature, b.id, b.id ORDER BY a.due_on LIMIT 5""",
    ("Case", "CAUSED_BY", "Issue"): """
        MATCH (a:Case)-[:CAUSED_BY]->(b:Issue), (a)-[:RAISED_BY]->(c:Customer {id: {customer}}) WHERE a.is_open
        RETURN a.id, a.id, b.id, b.id ORDER BY a.priority, a.opened_at LIMIT 6""",
    ("Issue", "FIXED_IN", "Release"): """
        MATCH (a:Issue)-[:FIXED_IN]->(b:Release), (k:Case)-[:CAUSED_BY]->(a), (k)-[:RAISED_BY]->(c:Customer
        {id: {customer}}) WHERE k.is_open RETURN DISTINCT a.id, a.id, b.id, b.name ORDER BY a.id LIMIT 6""",
    ("Contract", "WRITTEN_IN", "Document"): """
        MATCH (a:Contract)-[:WRITTEN_IN]->(b:Document), (a)-[:WITH_CUSTOMER]->(c:Customer {id: {customer}})
        RETURN a.id, a.id, b.id, b.title ORDER BY b.id LIMIT 3""",
}


def surroundings(graph: PersonalGraph, customer_id: str) -> tuple[list[PictureNode], list[PictureEdge]]:
    """The most important nodes up to two steps away."""
    nodes: dict[str, PictureNode] = {}
    edges: list[PictureEdge] = []
    for (start, kind, end), query in AROUND.items():
        for a, a_title, b, b_title in graph.ask(query.replace("{customer}", literal(customer_id))).values:
            for label, key, title in ((start, a, a_title), (end, b, b_title)):
                nodes.setdefault(f"{label}/{key}", PictureNode(f"{label}/{key}", label, str(title)))
            edges.append(PictureEdge(f"{start}/{a}", f"{end}/{b}", kind))
    return list(nodes.values()), edges
