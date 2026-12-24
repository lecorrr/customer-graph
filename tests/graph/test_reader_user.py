"""The database user of the API, with exactly the rights that docker/graph/start.sh gives it. It is
the second lock: whatever got past the query guard could still change nothing."""

import re
from pathlib import Path

import pytest
from falkordb import FalkorDB
from redis.exceptions import NoPermissionError

from customer_graph.graph import Graphs, publish_graph
from tests.graph.small import EVERYBODY, WordEmbedder, example

pytestmark = pytest.mark.graph
START = Path(__file__).resolve().parents[2] / "docker" / "graph" / "start.sh"


@pytest.fixture
def reader(db, tmp_path):
    publish_graph(db, example(tmp_path).publish("first"), WordEmbedder())
    (rights,) = re.findall(r"^user reader on #\S+ .*?\) (.+)$", START.read_text(), re.MULTILINE)
    db.execute_command("ACL", "SETUSER", "reader", "reset", "on", ">secret", *rights.split())
    address = db.connection.connection_pool.connection_kwargs
    yield FalkorDB(host=address["host"], port=address["port"], username="reader", password="secret")
    db.execute_command("ACL", "DELUSER", "reader")


def test_the_reader_can_do_what_the_api_needs(reader):
    graph = Graphs(reader, WordEmbedder()).for_person(EVERYBODY)
    assert graph.ask("MATCH (c:Customer) RETURN c.id AS id").as_dicts()
    assert graph.search("premium rounding")


@pytest.mark.parametrize(
    "command",
    [
        ("GRAPH.QUERY", "customers:1", "CREATE (:Customer {id: 'x'})"),
        ("GRAPH.QUERY", "customers:1", "MATCH (c) RETURN c"),
        ("GRAPH.DELETE", "customers:1"),
        ("GRAPH.COPY", "customers:1", "customers:9"),
        ("GRAPH.RO_QUERY", "other", "MATCH (c) RETURN c"),
        ("GRAPH.CONFIG", "GET", "*"),
        ("CONFIG", "GET", "*"),
        ("ACL", "LIST"),
        ("KEYS", "*"),
        ("FLUSHALL",),
        ("SHUTDOWN",),
    ],
    ids=" ".join,
)
def test_and_nothing_else(reader, command):
    with pytest.raises(NoPermissionError):
        reader.execute_command(*command)
