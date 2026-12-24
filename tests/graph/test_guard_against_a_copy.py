"""The promise of the guard, tested as a whole: a query over the full graph gives a person exactly
what the same query gives over a graph from which everything they may not read was removed."""

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from customer_graph.core.ontology import EDGES
from customer_graph.graph import PersonalGraph, Version
from tests.graph.small import WordEmbedder

pytestmark = pytest.mark.graph

KINDS = ["FOR_CUSTOMER", "PRICED_AT", "RAISED_BY", "CAUSED_BY", "THREATENS"]
ENDS = {kind: (EDGES[kind].start, EDGES[kind].end) for kind in KINDS}
# A number and a text for each label, so that queries have something to compare.
PROPERTIES = {
    "Customer": ("tier", "name"), "Opportunity": ("times_moved", "stage"), "Price": ("amount", "currency"),
    "Case": ("priority", "state"), "Issue": ("id", "status"), "RiskSignal": ("points", "kind"),
}  # fmt: skip
LABELS = list(PROPERTIES)
PEOPLE = ["a", "b", "c"]
readers = st.lists(st.sampled_from(PEOPLE), unique=True, max_size=3)


@dataclass(frozen=True)
class Node:
    label: str
    key: str
    number: int
    text: str
    readers: list[str]


@st.composite
def graph_parts(draw):
    nodes = [
        Node(label, f"{label}{i}", draw(st.integers(0, 3)), draw(st.sampled_from("xyz")), draw(readers))
        for i, label in enumerate(draw(st.lists(st.sampled_from(LABELS), min_size=2, max_size=12)))
    ]
    edges = []
    for kind, (start, end) in ENDS.items():
        pairs = [(a, b) for a in nodes for b in nodes if (a.label, b.label) == (start, end)]
        edges += [(kind, a, b, draw(readers)) for a, b in pairs if draw(st.booleans())]
    return nodes, edges


@st.composite
def queries(draw):
    kind = draw(st.sampled_from(KINDS))
    start, end = ENDS[kind]
    arrow = draw(st.sampled_from(["(a:{s})-[:{k}]->(b:{e})", "(b:{e})<-[:{k}]-(a:{s})", "(a:{s})-[:{k}]-(b:{e})"]))
    path = arrow.format(s=start, k=kind, e=end)
    number, text = PROPERTIES[start]
    condition = draw(
        st.sampled_from(["", f" WHERE a.{text} <> 'x'", f" WHERE NOT a.{number} = 1 OR b.id = 'Customer1'"])
    )
    optional = ""
    others = [k for k in KINDS if ENDS[k][1] == end and k != kind]
    if others and draw(st.booleans()):
        other = draw(st.sampled_from(others))
        optional = f" OPTIONAL MATCH (c:{ENDS[other][0]})-[:{other}]->(b)"
    returned = draw(
        st.sampled_from(
            [
                f"RETURN a.id AS one, a.{text} AS two, b.id AS three ORDER BY one, two, three",
                "RETURN b.id AS one, count(a) AS two, count(DISTINCT a.id) AS three ORDER BY one",
                "WITH b, count(a) AS n WHERE n > 1 RETURN b.id AS one, n AS two, 0 AS three ORDER BY one",
                f"RETURN DISTINCT a.{text} AS one, 1 AS two, 2 AS three ORDER BY one",
                *(["RETURN b.id AS one, count(c) AS two, c IS NULL AS three ORDER BY one, three"] if optional else []),
            ]
        )
    )
    lonely = f"MATCH (b:{end}) OPTIONAL MATCH (a:{start})-[:{kind}]->(b) "
    return (lonely if draw(st.booleans()) and not optional else f"MATCH {path}{condition}{optional} ") + returned


def build(db, name: str, nodes, edges) -> None:
    graph = db.select_graph(name)
    graph.query("CREATE (:Nothing)")
    for node in nodes:
        number, text = PROPERTIES[node.label]
        properties = {number: node.number, text: node.text, "id": node.key, "readers": node.readers}
        graph.query(f"CREATE (n:{node.label}) SET n = $properties", {"properties": properties})
    for kind, a, b, who in edges:
        match = (
            f"MATCH (a:{a.label} {{id: $a}}), (b:{b.label} {{id: $b}}) CREATE (a)-[e:{kind}]->(b) SET e.readers = $r"
        )
        graph.query(match, {"a": a.key, "b": b.key, "r": who})


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(parts=graph_parts(), me=st.lists(st.sampled_from(PEOPLE), unique=True, max_size=2), query=queries())
def test_a_query_sees_a_graph_that_contains_nothing_else(db, parts, me, query):
    nodes, edges = parts
    mine = [node for node in nodes if set(node.readers) & set(me)]
    my_edges = [e for e in edges if e[1] in mine and e[2] in mine and set(e[3]) & set(me)]
    answers = []
    for number, content in ((1, (nodes, edges)), (2, (mine, my_edges))):
        name = f"customers:{number}"
        if name in db.list_graphs():
            db.select_graph(name).delete()
        build(db, name, *content)
        version = Version(number, "p", datetime(2026, 12, 14, tzinfo=UTC), {}, "words")
        answers.append(PersonalGraph(version, frozenset(me), db, WordEmbedder()).ask(query))
    full, copy = answers
    assert full == copy
