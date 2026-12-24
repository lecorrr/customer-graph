import pytest
from falkordb import FalkorDB
from redis.exceptions import LockError

from customer_graph.graph import IncompleteGraph, NoGraph, Versions, publish_graph
from tests.graph.small import LEGAL, WordEmbedder, example

pytestmark = pytest.mark.graph


def test_the_first_publication_becomes_live(db, tmp_path):
    loaded = publish_graph(db, example(tmp_path).publish("first"), WordEmbedder())
    live = Versions(db).live()
    assert (loaded.nodes, loaded.edges, loaded.passages, loaded.embedded) == (12, 12, 4, 4)
    assert (live.graph, live.publication, live.last_batches) == (
        "customers:1", "first", {"salesforce": "20261214T060000Z"},
    )  # fmt: skip


def test_the_same_publication_is_not_loaded_twice(db, tmp_path):
    tables = example(tmp_path).publish("first")
    publish_graph(db, tables, WordEmbedder())
    assert publish_graph(db, tables, WordEmbedder()) is None


def test_only_new_texts_are_embedded_again(db, tmp_path):
    gold = example(tmp_path)
    publish_graph(db, gold.publish("first"), WordEmbedder())
    gold.passage("Document/doc-1", 2, "Signed in Stockholm.", (LEGAL,), customer_id="C-1")
    embedder = WordEmbedder()
    loaded = publish_graph(db, gold.publish("second"), embedder)
    assert loaded.embedded == 1
    assert embedder.embedded == ["Norrland Liv | doc-1\nSigned in Stockholm."]


def test_an_edge_to_nothing_stops_the_publication_and_the_old_graph_stays(db, tmp_path):
    gold = example(tmp_path)
    publish_graph(db, gold.publish("first"), WordEmbedder())
    gold.edge("Case/CS1", "RAISED_BY", "Customer/C-99")
    with pytest.raises(IncompleteGraph, match="RAISED_BY: 2 of 3"):
        publish_graph(db, gold.publish("second"), WordEmbedder())
    assert Versions(db).live().publication == "first"


def test_a_label_the_ontology_does_not_know_stops_the_publication(db, tmp_path):
    gold = example(tmp_path)
    gold.node("Secret", "S-1")
    with pytest.raises(IncompleteGraph, match="does not know: Secret"):
        publish_graph(db, gold.publish("first"), WordEmbedder())
    with pytest.raises(NoGraph):
        Versions(db).live()


def test_two_versions_are_kept_and_the_earlier_one_can_be_made_live_again(db, tmp_path):
    gold = example(tmp_path)
    for name in ("first", "second", "third"):
        publish_graph(db, gold.publish(name), WordEmbedder())
    versions = Versions(db)
    assert [v.publication for v in versions.all()] == ["second", "third"]
    assert "customers:1" not in db.list_graphs()
    assert versions.roll_back().publication == "second"
    assert versions.live().publication == "second"
    with pytest.raises(NoGraph, match="no earlier version"):
        versions.roll_back()


def test_after_a_roll_back_the_next_publication_gets_a_new_number(db, tmp_path):
    gold = example(tmp_path)
    for name in ("first", "second"):
        publish_graph(db, gold.publish(name), WordEmbedder())
    Versions(db).roll_back()
    assert publish_graph(db, gold.publish("third"), WordEmbedder()).version.number == 3


def test_two_publications_at_once_are_refused(db: FalkorDB, tmp_path):
    tables = example(tmp_path).publish("first")
    with db.connection.lock("customers:lock", timeout=60), pytest.raises(LockError):
        publish_graph(db, tables, WordEmbedder())
