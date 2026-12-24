"""The two notebooks as Fabric runs them: the parameters come first, then every cell in order."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from customer_lakehouse import cli
from customer_lakehouse import lake as lakes
from customer_lakehouse.gold.quality import Finding

ITEMS = Path(__file__).resolve().parents[2] / "fabric"

pytestmark = pytest.mark.spark


def run(name: str, spark, **parameters: str) -> str:
    """What the notebook ends with. Fabric puts the given values behind the cell with parameters."""
    source = (ITEMS / f"{name}.Notebook" / "notebook-content.py").read_text()
    before, after = source.split("# CELL ********************", 1)
    given = "\n".join(f"{key} = {value!r}" for key, value in parameters.items())
    ended: list[str] = []
    session = {"spark": spark, "notebookutils": SimpleNamespace(notebook=SimpleNamespace(exit=ended.append))}
    exec(compile(f"{before}\n{given}\n{after}", name, "exec"), session)  # noqa: S102 - our own notebook
    return ended[0]


def test_load_takes_in_what_has_landed(lake, land, monkeypatch):
    land("20261214T060000Z", ("release", "1", 14, {"name": "26.4"}))
    places = []

    def onelake(spark, workspace, lakehouse):
        places.append((spark, workspace, lakehouse))
        return lake

    monkeypatch.setattr(lakes, "onelake", onelake)
    assert run("load", lake.spark, workspace="ws", lakehouse="lh") == "1 new records"
    assert places == [(lake.spark, "ws", "lh")]


def test_publish_hands_on_the_company_and_the_moment(lake, monkeypatch):
    asked = []

    def publish(where, company, now):
        asked.append((where, company.own_domain, company.customer_sites, now.isoformat()))
        return [Finding("customers", 0, 5, 0.0)]

    monkeypatch.setattr(cli, "publish", publish)
    monkeypatch.setattr(lakes, "onelake", lambda *_: lake)
    given = {"workspace": "ws", "lakehouse": "lh", "now": "2026-12-14T06:00:00+00:00", "own_domain": "larkmoor.example"}
    assert run("publish", lake.spark, **given, customer_sites='["Contracts"]') == "1 rules hold"
    assert asked == [(lake, "larkmoor.example", ("Contracts",), "2026-12-14T06:00:00+00:00")]


def test_a_lakehouse_without_ids_is_refused(lake):
    with pytest.raises(ValueError, match="ids of the workspace and the lakehouse"):
        run("load", lake.spark)


def test_onelake_is_addressed_by_ids(lake):
    there = lakes.onelake(lake.spark, "ws", "lh")
    assert there.path("gold", "customers") == "abfss://ws@onelake.dfs.fabric.microsoft.com/lh/Tables/gold/customers"
    assert there.files == "abfss://ws@onelake.dfs.fabric.microsoft.com/lh/Files"
