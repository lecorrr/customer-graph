"""The commands that watch over the graph, run as an operator runs them."""

import json
import logging
import os
import pkgutil

import pytest
import uvicorn

from customer_graph import cli, wiring
from customer_graph.api.limits import TooMany
from customer_graph.graph import Versions, publish_graph
from larkmoor.apis import Office
from larkmoor.apis.office import TENANT
from tests.conftest import running
from tests.graph.small import WordEmbedder, example

pytestmark = pytest.mark.graph


@pytest.fixture(autouse=True)
def settings(db, tmp_path, monkeypatch):
    """The example settings, with the test's database."""
    monkeypatch.setenv("CG_FALKORDB_URL", os.environ["TEST_FALKORDB_URL"])
    monkeypatch.setenv("CG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CG_OWN_DOMAIN", "larkmoor.example")
    monkeypatch.setenv("CG_CONTRACT_SITES", '["Contracts"]')
    monkeypatch.setenv("CG_CUSTOMER_SITES", '["Contracts"]')
    monkeypatch.chdir(tmp_path)
    root = logging.getLogger()
    before = root.handlers[:]
    yield
    # A command writes its log to what is captured now and closed later.
    root.handlers[:] = before


def test_a_bad_version_is_taken_back(db, tmp_path, capsys):
    gold = example(tmp_path)
    publish_graph(db, gold.publish("first"), WordEmbedder())
    publish_graph(db, gold.publish("second"), WordEmbedder())
    assert cli.main(["status"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert (shown["live"], shown["others"]) == ("customers:2", ["customers:1"])
    assert shown["last_batches"] == {"salesforce": "20261214T060000Z"}
    assert cli.main(["roll-back"]) == 0
    assert json.loads(capsys.readouterr().out) == {"live": "customers:1"}
    assert Versions(db).live().graph == "customers:1"


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("status", "customer-graph status: "),
        ("roll-back", "customer-graph roll-back: "),
        ("publish", "run 'customer-graph download-model'"),
    ],
)
def test_what_cannot_work_is_said_in_one_line(command, reason, capsys):
    assert cli.main([command]) == 2
    said = capsys.readouterr().err
    assert reason in said
    assert said.count("\n") == 1


def test_a_misspelt_setting_stops_every_command(monkeypatch, capsys):
    monkeypatch.setenv("CG_FALKORDB_ULR", "redis://127.0.0.1")
    assert cli.main(["status"]) == 2
    assert "unknown settings: CG_FALKORDB_ULR" in capsys.readouterr().err


@pytest.fixture
def served(world, monkeypatch):
    """What `serve` needs beside the graph: somewhere to sign in, and a model for the search."""
    monkeypatch.setattr(wiring, "MiniLm", lambda folder: WordEmbedder())
    monkeypatch.setenv(cli.QUESTIONS_FILE, "taken back after the test")
    monkeypatch.setenv("CG_SIGN_IN__AUDIENCE", "app-1")
    monkeypatch.setenv("CG_SIGN_IN__SCOPE", "api://app-1/Customers.Read")
    monkeypatch.setenv("CG_SIGN_IN__PAGE_CLIENT_ID", "page-1")
    with running(Office(world)) as address:
        monkeypatch.setenv("CG_SIGN_IN__ISSUER", f"{address}/entra/{TENANT}/v2.0")
        yield


def test_several_processes_count_the_questions_of_a_person_together(served, monkeypatch):
    """uvicorn starts them. Here they are built one after the other, from what each of them inherits."""
    counted = []

    def run(app, *, factory, workers, **_):
        monkeypatch.setattr(cli, "create_app", lambda services: services.allowance)
        one, other = [pkgutil.resolve_name(app)() for _ in range(workers)]
        with one.one_question("ada"), other.one_question("ada"):
            for process in (one, other):
                with pytest.raises(TooMany), process.one_question("ada"):
                    pass
                counted.append(process)

    monkeypatch.setattr(uvicorn, "run", run)
    assert cli.main(["serve", "--processes", "2"]) == 0
    assert len(counted) == 2


def test_a_process_may_take_its_time_to_start(served, monkeypatch):
    """uvicorn kills one that gives no sign of life, by default after 5 seconds. With half a processor our
    processes need 20 to load, so none of them ever came up."""
    given = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: given.update(options))
    assert cli.main(["serve", "--processes", "2"]) == 0
    assert given["timeout_worker_healthcheck"] >= 60


@pytest.mark.parametrize(
    ("missing", "reason"),
    [
        ({"CG_SIGN_IN__ISSUER": "http://127.0.0.1:9/v2.0"}, "cannot read http://127.0.0.1:9/v2.0/.well-known"),
        ({"CG_FALKORDB_URL": "redis://127.0.0.1:9"}, "Connection refused"),
    ],
)
def test_no_process_starts_when_all_would_fail(served, monkeypatch, capsys, missing, reason):
    for name, value in missing.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(uvicorn, "run", lambda *_, **__: pytest.fail("it started"))
    assert cli.main(["serve", "--processes", "2"]) == 2
    assert capsys.readouterr().err.count(reason) == 1


@pytest.mark.parametrize("number", ["0", "-1", "two", ""])
def test_a_server_has_at_least_one_process(number, capsys):
    with pytest.raises(SystemExit):
        cli.main(["serve", "--processes", number])
    assert "there has to be at least one" in capsys.readouterr().err
