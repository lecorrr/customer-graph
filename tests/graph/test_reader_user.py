"""The database user of the API, with exactly the rights that docker/graph/start.sh gives it. It is
the second lock: whatever got past the query guard could still change nothing."""

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from falkordb import FalkorDB
from redis.exceptions import NoPermissionError

from customer_graph import wiring
from customer_graph.graph import Graphs, publish_graph
from tests.graph.small import EVERYBODY, WordEmbedder, example
from tests.unit.test_settings import settings_with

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


def test_a_crowd_waits_for_its_turn_instead_of_being_refused(reader, tmp_path):
    """The database refuses a query when too many wait already."""
    address = reader.connection.connection_pool.connection_kwargs
    url = f"redis://{address['host']}:{address['port']}"
    settings = settings_with(tmp_path, f"CG_FALKORDB_URL={url}", "CG_FALKORDB_READER_PASSWORD=secret")
    graph = wiring.graph_reader(settings).select_graph("customers:1")
    with ThreadPoolExecutor(100) as crowd:
        counts = crowd.map(lambda _: graph.ro_query("UNWIND range(1, 200000) AS n RETURN count(n)"), range(200))
        assert [count.result_set for count in counts] == [[[200000]]] * 200
