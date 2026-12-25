"""What the query language refuses, and how it says so. The model reads these messages and tries
again, so each names what is wrong and most name what to write instead."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from customer_graph.core.cypher import QueryRefused, guard
from customer_graph.core.ontology import NODES

C = "MATCH (c:Customer) "
REFUSED = [
    # Nothing that writes, calls or leaves the graph
    ("CREATE (c:Customer)", "CREATE is not available here: the graph can only be read"),
    (C + "SET c.name = 'x' RETURN c.id", "SET is not available here: the graph can only be read"),
    (C + "DETACH DELETE c", "DETACH is not available here: the graph can only be read"),
    ("CALL db.labels()", "CALL is not available here: procedures cannot be called"),
    ("LOAD CSV FROM 'x' AS row RETURN row", "LOAD is not available here"),
    (C + "RETURN c.id UNION MATCH (p:Product) RETURN p.id", "UNION is not available here: ask two questions instead"),
    ("RETURN 1 AS one", "a query starts with MATCH"),
    (C + "RETURN c.id; MATCH (p:Person) RETURN p.id", "unexpected character ';' at position"),
    (C + "WHERE c.id = $me RETURN c.id", "write values into the query itself"),
    (C + "RETURN c.id // all", "at position"),
    (C + "RETURN c.name, 'a\\x' AS b", r"unknown escape \\x in a text"),
    (C + "WHERE c.id = 'x' " + "AND c.id = 'x' " * 400 + "RETURN c.id", "the query is longer than"),
    (C + "WHERE " + "(" * 40 + "true" + ")" * 40 + " RETURN c.id", "nested too deeply"),
    (C, "expected MATCH, OPTIONAL MATCH, WITH or RETURN at the end"),
    (C + "RETURN c.id LIMIT 5 MATCH (p:Person)", "expected nothing after RETURN"),
    (C + "RETURN c.id LIMIT many", "expected a whole number at position"),
    # Patterns
    ("MATCH (c:Customer)-[:ABOUT*1..3]->(i:Issue) RETURN c.id", "paths of variable length are not available"),
    ("MATCH (c:Contract)<-[:COVERS]->(k:Customer) RETURN c.id", "an edge points in one direction"),
    ("MATCH (c) RETURN c.id", r"give the node (c) a label, such as (c:Customer)"),
    ("MATCH (c:Client) RETURN c.id", "there is no label Client; the labels are Customer, Person"),
    ("MATCH (:Contract)-[k:WITH_CUSTOMER]->(:Customer) MATCH (k) RETURN 1 AS one", "k is not a node"),
    (C + "MATCH (c {name: 'x'}) RETURN c.id", "c is already a Customer; put further conditions into WHERE"),
    ("MATCH (k:Contract)-->(c:Customer) RETURN c.id", "say which type of edge connects two nodes, such as"),
    ("MATCH (k:Contract)-[:BELONGS_TO]->(c:Customer) RETURN c.id", "there is no edge type BELONGS_TO"),
    ("MATCH (k:Contract)<-[:WITH_CUSTOMER]-(c:Customer) RETURN c.id",
     "WITH_CUSTOMER does not connect Contract and Customer like that; it is (:Contract)-[:WITH_CUSTOMER]->(:Customer)"),
    ("MATCH (a:Contract)-[k:WITH_CUSTOMER]->(:Customer), (b:Contract)-[k:WITH_CUSTOMER]->(:Customer) RETURN a.id",
     "k is used twice"),
    ("MATCH (c:Customer)-[:PART_OF]-(d:Customer) RETURN c.id", "say in which direction PART_OF points"),
    ("MATCH " + ", ".join(f"(c{n}:Customer)" for n in range(13)) + " RETURN c1.id",
     "names more than 12 nodes; ask in smaller steps"),
    (C + "WHERE (c)-[:PART_OF]->(:Customer) RETURN c.id", "a pattern cannot be a condition; use OPTIONAL MATCH"),
    # Names
    ("MATCH (_c:Customer) RETURN _c.id", "a variable cannot start with an underscore: _c"),
    (C + "RETURN c.id AS _id", "a name cannot start with an underscore: _id"),
    (C + "RETURN d.id", "there is no variable d here; known are: c"),
    (C + "WITH c.name AS name RETURN c.id", "there is no variable c here; known are: name"),
    (C + "RETURN c.revenue", "Customer has no property revenue; it has id, name"),
    (C + "RETURN c.name AS x, c.id AS x", "two columns are called x"),
    # Who may read something is nobody's business
    (C + "RETURN c.readers", "Customer has no property readers"),
    (C + "WHERE 'x' IN c.readers RETURN c.id", "Customer has no property readers"),
    ("MATCH (c:Customer {readers: 'x'}) RETURN c.id", "Customer has no property readers"),
    # Results
    (C + "RETURN c", "return properties such as c.id, not the whole node or edge"),
    (C + "WITH toUpper(c.name) RETURN 1 AS x", "give toUpper(c.name) a name: toUpper(c.name) AS …"),
    (C + "WHERE c = 'x' RETURN c.id", "c is a node or an edge; use one of its properties, such as c.id"),
    ("MATCH (c:Customer) WITH c.name AS name RETURN name.first", "name has no properties"),
    # Functions
    (C + "WHERE c.customer_since > date('2020-01-01') RETURN c.id", "days are texts such as '2026-12-31'"),
    (C + "RETURN shortestPath(c.id) AS x", "there is no function shortestpath; there are count, sum"),
    (C + "WHERE count(c) > 1 RETURN c.id", "count() belongs into WITH or RETURN; name the result there"),
    (C + "RETURN sum(count(c)) AS x", "count() belongs into WITH or RETURN"),
    (C + "RETURN sum(*) AS x", "sum(*) does not exist"),
    (C + "RETURN substring(c.name) AS x", "substring() takes 2 to 3 arguments"),
    (C + "RETURN size(c.name, 1) AS x", "size() takes 1 arguments"),
    ("MATCH (p:Price) RETURN sum(p.amount) AS total",
     "amounts come in several currencies: put p.currency beside sum(p.amount)"),
]  # fmt: skip


@pytest.mark.parametrize(("query", "message"), REFUSED, ids=[query[:60] for query, _ in REFUSED])
def test_a_refusal_says_what_is_wrong(query, message):
    with pytest.raises(QueryRefused) as refusal:
        guard(query)
    assert message.replace(r"\\", "\\") in str(refusal.value)


def test_every_node_and_edge_is_filtered_and_values_travel_apart():
    query = guard("MATCH (k:Contract)-[:WITH_CUSTOMER]->(c:Customer {name: 'O\\'Neill'}) RETURN k.id, c.id")
    assert query.text.count("WHERE reader IN $me)") == 3
    assert "O'Neill" not in query.text
    assert "O'Neill" in query.parameters.values()
    assert (query.columns, query.labels) == (("k.id", "c.id"), ("Contract", "Customer"))


def test_a_query_of_our_own_may_name_values_that_come_later():
    query = guard("MATCH (c:Customer {id: $customer}) WHERE c.name IN $names RETURN c.id", {"customer", "names"})
    assert "{id: $customer}" in query.text
    assert "(c.name IN $names)" in query.text
    assert not query.parameters


@pytest.mark.parametrize("name", ["me", "other", "customers", "p0"])
def test_only_the_names_that_were_announced_may_stand_in_it(name):
    with pytest.raises(QueryRefused, match="unexpected character"):
        guard(f"MATCH (c:Customer {{id: ${name}}}) RETURN c.id", {"customer"})


def test_a_choice_of_conditions_cannot_get_around_the_filter():
    query = guard("MATCH (c:Customer) WHERE c.tier = 'gold' OR true RETURN c.id")
    condition = query.text.split(" WHERE ", 1)[1]
    assert condition.startswith("any(reader IN c.readers WHERE reader IN $me) AND (")


WORDS = [
    "MATCH", "OPTIONAL MATCH", "WHERE", "WITH", "RETURN", "ORDER BY", "LIMIT", "AS", "OR", "NOT", "NULL", "(", ")", "[",
    "]", "{", "}", ":", ",", ".", "-", "->", "<-", "=", "<>", "*", "c", "k", "Customer", "Contract", "WITH_CUSTOMER",
    "readers", "id", "name", "count", "'x'", "$me", "3", "any", "reader", "IN", "DELETE", "CALL", ";", "`", "/*", "//",
]  # fmt: skip


@given(st.lists(st.sampled_from(WORDS), max_size=25).map(" ".join) | st.text(max_size=60))
def test_whatever_comes_in_is_refused_or_filtered(text):
    for query in (text, f"MATCH (c:Customer) {text} RETURN c.id"):
        try:
            guarded = guard(query)
        except QueryRefused:
            continue
        nodes = sum(guarded.text.count(f":{label}") for label in NODES)
        assert guarded.text.count(".readers WHERE reader IN $me)") >= nodes > 0
        assert not {"DELETE", "CALL", ";", "`"} & set(guarded.text.split())
