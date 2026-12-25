"""What one person gets to see. The small graph: sales knows prices, support cases, legal contracts."""

from itertools import permutations

import pytest
from falkordb import FalkorDB

from customer_graph.assistant import Links, look_up
from customer_graph.core.cypher import GuardedQuery, QueryRefused
from customer_graph.graph import (
    GraphFailed,
    Graphs,
    LeakPrevented,
    UnknownCustomer,
    customer_brief,
    customer_list,
    personal,
    publish_graph,
    surroundings,
)  # fmt: skip
from customer_graph.graph.personal import PASSAGE_FIELDS, PersonalGraph
from tests.graph.small import EVERYBODY, LEGAL, SALES, SUPPORT, WordEmbedder, example

pytestmark = pytest.mark.graph


@pytest.fixture
def graphs(db, tmp_path) -> Graphs:
    publish_graph(db, example(tmp_path).publish("first"), WordEmbedder())
    return Graphs(db, WordEmbedder())


COUNTS = {
    "MATCH (n:Price) RETURN count(n)": {SALES: 1, SUPPORT: 0, LEGAL: 0},
    "MATCH (n:Case) RETURN count(n)": {SALES: 0, SUPPORT: 2, LEGAL: 0},
    "MATCH (n:Contract)-[:WITH_CUSTOMER]->(:Customer) RETURN count(n)": {SALES: 0, SUPPORT: 0, LEGAL: 1},
    # The issue may be read by sales, but not that a case comes from it.
    "MATCH (:Case)-[:CAUSED_BY]->(n:Issue) RETURN count(n)": {SALES: 0, SUPPORT: 1, LEGAL: 0},
    "MATCH (n:Issue) RETURN count(n)": {SALES: 1, SUPPORT: 1, LEGAL: 0},
    "MATCH (c:Customer {id: 'C-1'}) OPTIONAL MATCH (r:RiskSignal)-[:THREATENS]->(c) RETURN sum(r.points)": {
        SALES: 15, SUPPORT: 10, LEGAL: 0,
    },
    "MATCH (c:Customer) OPTIONAL MATCH (k:Case)-[:RAISED_BY]->(c) WITH c, k WHERE k IS NULL RETURN count(c)": {
        SALES: 2, SUPPORT: 0, LEGAL: 2,
    },
}  # fmt: skip


@pytest.mark.parametrize("query", COUNTS)
def test_a_query_counts_only_what_the_person_may_read(graphs, query):
    found = {group: graphs.for_person([group]).ask(query).values[0][0] for group in COUNTS[query]}
    assert found == COUNTS[query]


@pytest.mark.parametrize("variable", ["n", "reader", "me", "p0", "readers", "any"])
def test_whoever_is_in_no_group_sees_nothing_whatever_the_variable_is_called(graphs, variable):
    """The condition the guard adds has a variable of its own, and a query could use the same name."""
    nobody = graphs.for_person(["somebody"])
    try:
        rows = nobody.ask(f"MATCH ({variable}:Customer) RETURN {variable}.name")
    except (QueryRefused, GraphFailed):
        return
    assert rows.values == ()


def test_somebody_in_several_groups_sees_what_each_of_them_sees(graphs):
    both = graphs.for_person([SALES, SUPPORT])
    signals = both.ask("MATCH (r:RiskSignal)-[:THREATENS]->(c:Customer) RETURN c.id, sum(r.points) AS points")
    assert signals.as_dicts() == [{"c.id": "C-1", "points": 25}]
    assert signals.labels == ("Customer", None)


def test_a_query_of_our_own_is_checked_once_and_answers_each_person_for_themselves(graphs, monkeypatch):
    checked, check = [], personal.guard
    monkeypatch.setattr(personal, "guard", lambda query, given: checked.append(query) or check(query, given))
    query = "MATCH (r:RiskSignal)-[:THREATENS]->(c:Customer {id: $customer}) WHERE r.points > 1 RETURN sum(r.points)"
    for _ in range(2):
        points = {
            (group, customer): graphs.for_person([group]).ask_own(query, customer=customer).values[0][0]
            for group in EVERYBODY
            for customer in ("C-1", "C-2")
        }
        assert {who: number for who, number in points.items() if number} == {(SALES, "C-1"): 15, (SUPPORT, "C-1"): 10}
    assert checked == [query]


def test_the_next_person_and_the_next_customer_need_no_further_check(graphs, monkeypatch):
    def open_every_page(groups, customer):
        graph = graphs.for_person(groups)
        customer_list(graph)
        surroundings(graph, customer)
        brief = customer_brief(graph, customer)
        look_up(graph, Links(), [(label, key) for rows in brief.values() for label, key in _records(rows)])

    open_every_page(EVERYBODY, "C-1")
    monkeypatch.setattr(personal, "guard", lambda query, given: pytest.fail(f"checked again: {query}"))
    for group in EVERYBODY:
        for customer in ("C-1", "C-2"):
            open_every_page([group], customer)


def _records(rows):
    return [(label, key) for row in rows.values for label, key in zip(rows.labels, row, strict=True) if label and key]


def test_no_value_can_take_the_place_of_the_rights(graphs):
    nobody = graphs.for_person(["somebody"])
    assert nobody.ask_own("MATCH (c:Customer) RETURN count(c)", me=list(EVERYBODY)).values == ((0,),)


def test_more_rows_than_fit_are_announced(graphs):
    few = graphs.for_person(EVERYBODY).ask("MATCH (c:Customer) RETURN c.id ORDER BY c.id LIMIT 1")
    assert (few.values, few.is_cut_off) == ((("C-1",),), True)


def test_all_rows_are_fetched_page_by_page(db, tmp_path):
    gold = example(tmp_path)
    for number in range(100, 225):
        gold.node("Customer", f"C-{number}", name=f"Customer {number}")
    publish_graph(db, gold.publish("first"), WordEmbedder())
    query = "MATCH (c:Customer) RETURN c.id AS id ORDER BY id"
    graph = Graphs(db, WordEmbedder()).for_person(EVERYBODY)
    assert len(graph.ask(query).values) == 50
    ids = [row["id"] for row in graph.ask_all(query)]
    assert ids == sorted({"C-1", "C-2", *(f"C-{number}" for number in range(100, 225))})


def test_the_search_finds_only_what_may_be_read(graphs):
    question = "notice before the term ends"
    assert graphs.for_person([LEGAL]).search(question)[0].id == "doc-1#0"
    for group in (SALES, SUPPORT):
        assert all(p.parent_id != "doc-1" for p in graphs.for_person([group]).search(question))
    assert graphs.for_person(["somebody"]).search(question) == []


def test_better_hits_of_others_do_not_push_out_what_may_be_read(db, tmp_path):
    """An index that ranks first and filters afterwards would find nothing here."""
    gold = example(tmp_path)
    for number in range(100):
        gold.passage(f"Document/secret-{number}", 0, "premium rounding premium rounding", (LEGAL,))
    publish_graph(db, gold.publish("first"), WordEmbedder())
    found = Graphs(db, WordEmbedder()).for_person([SALES]).search("premium rounding")
    assert [p.id for p in found] == ["POL-1#0"]


def test_what_others_may_read_does_not_move_the_order(db, tmp_path):
    """Otherwise anybody could learn from the order how often a word stands in closed documents."""
    gold = example(tmp_path)
    gold.passage("Document/a", 0, "The rebate was discussed.", (SALES,))
    gold.passage("Document/b", 0, "The holiday was discussed.", (SALES,))
    for number in range(30):
        gold.passage(f"Document/secret-{number}", 0, "A rebate for somebody else.", (LEGAL,))
    publish_graph(db, gold.publish("first"), WordEmbedder())
    found = Graphs(db, WordEmbedder()).for_person([SALES]).search("holiday rebate", rankings=("words",))
    assert [p.id for p in found] == ["a#0", "b#0"], "both words are equally rare in what sales may read"


def test_the_name_of_the_customer_does_not_beat_the_word_that_matters(db, tmp_path):
    """The name stands beside every passage of the customer and is rare among all of them, so the
    index gives it the highest score."""
    gold = example(tmp_path)
    for number in range(90):
        text = "A notice about the holidays." if number % 3 == 0 else "Nothing of interest."
        gold.passage(f"Document/other-{number}", 0, text, customer_id="C-2")
    for number in range(5):
        gold.passage("Document/minutes", number, "Norrland Liv sent two people to the meeting.", customer_id="C-1")
    gold.passage("Document/terms", 3, "Notice: a notice needs the form of a letter of notice.", customer_id="C-1")
    publish_graph(db, gold.publish("first"), WordEmbedder())
    graph = Graphs(db, WordEmbedder()).for_person([SALES])
    for customer in ("C-1", None):
        found = graph.search("When can Norrland Liv give notice?", customer, rankings=("words",))
        assert found[0].id == "terms#3"


def test_the_order_in_which_the_database_answers_does_not_decide_a_tie(graphs, monkeypatch):
    """The words of "a" and "b" weigh the same. Added up in another order, a sum of fractions can
    differ in its last digit, and the next graph would then rank them the other way round."""
    holders = [
        ["alpha", ["a", "b"]], ["beta", ["a", "y1", "y2"]], ["gamma", ["b", "z1", "z2"]],
        ["delta", ["a", "b", "v1", "v2", "v3", "v4", "v5"]],
    ]  # fmt: skip
    person, orders = graphs.for_person(EVERYBODY), set()
    for rows in permutations(holders):
        monkeypatch.setattr(
            PersonalGraph, "_run", lambda self, query, _, rows=rows: [[20]] if "count(p)" in query else rows
        )
        orders.add(tuple(person._by_words("alpha beta gamma delta", None)))
    assert len(orders) == 1


@pytest.mark.parametrize("text", ["@text:(a) | -b*", "\"'\\ {}[]", "%%%", "ü ñ 契約", "a" * 300, "the of and"])
def test_no_text_breaks_the_search(graphs, text):
    graphs.for_person(EVERYBODY).search(text)


def test_the_search_can_be_limited_to_a_customer(graphs):
    found = graphs.for_person(EVERYBODY).search("premium", customer_id="C-1")
    assert {p.customer_id for p in found} == {"C-1"}


def test_a_document_is_read_in_its_order(graphs):
    legal, sales = graphs.for_person([LEGAL]), graphs.for_person([SALES])
    assert [p.number for p in legal.read_document("doc-1")] == [0, 1]
    assert [p.number for p in legal.read_document("doc-1", start=1)] == [1]
    assert sales.read_document("doc-1") == []


def test_a_passage_that_slipped_through_the_query_is_stopped(graphs):
    """The second lock. It must hold even if the condition in the query is lost one day."""
    unsafe = f"MATCH (p:Passage) RETURN {PASSAGE_FIELDS}"
    with pytest.raises(LeakPrevented, match="may not read"):
        graphs.for_person([SALES])._passages(unsafe, {})


def test_a_query_that_the_database_refuses_fails_with_a_reason(graphs):
    broken = GuardedQuery("MATCH (n:Customer) RETURN nonsense(n)", {}, ("x",), (None,), 5)
    with pytest.raises(GraphFailed, match="refused the query"):
        graphs.for_person(EVERYBODY).ask(broken)


def test_a_database_that_has_gone_is_named_as_the_reason(empty_db):
    """Already the first question to it, which version is live, must fail like all others."""
    address = empty_db.connection.connection_pool.connection_kwargs
    db = FalkorDB(host=address["host"], port=address["port"], password=address["password"])
    db.connection.connection_pool.reset()
    db.connection.connection_pool.connection_kwargs["port"] = 9
    with pytest.raises(GraphFailed, match="does not answer"):
        Graphs(db, WordEmbedder()).for_person(EVERYBODY)


def test_the_brief_leaves_sections_empty_that_are_not_for_this_person(graphs):
    brief = customer_brief(graphs.for_person([SALES]), "C-1")
    filled = {name for name, rows in brief.items() if rows.values}
    assert filled == {"customer", "open_deals", "risk_signals"}
    assert brief["open_deals"].as_dicts()[0]["amount"] == 349000.0


@pytest.mark.parametrize("customer_id", ["C-99", "' OR 1=1", ""])
def test_a_customer_that_does_not_exist_and_one_that_may_not_be_seen_look_the_same(graphs, customer_id):
    with pytest.raises(UnknownCustomer):
        customer_brief(graphs.for_person(EVERYBODY), customer_id)
    with pytest.raises(UnknownCustomer):
        customer_brief(graphs.for_person(["somebody"]), "C-1")


def test_the_list_shows_each_person_their_own_risk(graphs):
    points = {
        group: [(row["name"], row["risk_points"]) for row in customer_list(graphs.for_person([group]))]
        for group in (SALES, SUPPORT, LEGAL)
    }
    assert points == {
        SALES: [("Norrland Liv", 15), ("Alpen Vita", 0)],
        SUPPORT: [("Norrland Liv", 10), ("Alpen Vita", 0)],
        LEGAL: [("Alpen Vita", 0), ("Norrland Liv", 0)],
    }
    assert customer_list(graphs.for_person([LEGAL]))[1]["last_notice_day"] == "2026-11-02"


def test_the_picture_holds_the_records_around_a_customer(graphs):
    nodes, edges = surroundings(graphs.for_person([SUPPORT]), "C-1")
    assert {node.id for node in nodes} == {"Customer/C-1", "Case/CS1", "RiskSignal/risk-1", "Issue/POL-1"}
    assert ("Case/CS1", "Issue/POL-1", "CAUSED_BY") in {(e.source, e.target, e.kind) for e in edges}


def test_a_process_with_another_embedding_model_refuses_to_answer(graphs, db):
    class Other(WordEmbedder):
        name = "other"

    with pytest.raises(GraphFailed, match="built with words, this process uses other"):
        Graphs(db, Other()).for_person(EVERYBODY)
