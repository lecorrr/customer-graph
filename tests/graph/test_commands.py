"""The commands that watch over the graph, run as an operator runs them."""

import json
import logging
import os

import pytest

from customer_graph import cli
from customer_graph.graph import Versions, publish_graph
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
