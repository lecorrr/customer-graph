"""Our items through Microsoft's own deployment tool, into a stand-in for the workspace.

The tool reads and changes the items as it would for Fabric; only its last step, the request, ends
here. Whether Fabric accepts them has not been tried: that needs a workspace."""

import base64
import json
import shutil
import time
import uuid
from typing import Any

import deploy_fabric
import pytest
from azure.core.credentials import AccessToken
from fabric_cicd._common import _fabric_endpoint

WORKSPACE = "7a1c0f5e-52b4-4c0e-9d4f-2f6d1b8e3a10"
WHEELS = "customer_lakehouse.Environment/Libraries/CustomLibraries"
CONNECTION = "c0ffee00-0000-4000-8000-000000000001"


class Fabric:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []
        self.bound: list[dict[str, Any]] = []

    def invoke(self, method: str, url: str, body: Any = "{}", **__) -> dict[str, Any]:
        path = tuple(url.split("/v1/")[1].partition("?")[0].strip("/").split("/"))
        if method == "GET":
            return ok(self._read(path))
        return ok(self._write(path[2:], json.loads(body) if isinstance(body, str) else body))

    def _read(self, path: tuple[str, ...]) -> dict[str, Any]:
        published = {"properties": {"publishDetails": {"state": "Success"}}}
        kind = {"path": "x", "type": "AzureDataLakeStorage"}
        lists = {
            ("connections",): [{"id": CONNECTION, "connectivityType": "ShareableCloud", "connectionDetails": kind}],
            ("items",): list(self.items.values()),
            ("folders",): [],
            ("environments",): [item | published for item in self.items.values() if item["type"] == "Environment"],
        }
        match path:
            case ("workspaces", _):
                return {"id": WORKSPACE, "displayName": "test", "capacityId": str(uuid.uuid4())}
            case (*_, "lakehouses", item):
                return self.items[item] | {"properties": {"sqlEndpointProperties": {"provisioningStatus": "Success"}}}
            case (*_, "items", _, "connections"):
                return {"value": [{"id": None, "connectivityType": "None", "connectionDetails": kind}]}
        return {"value": lists[path[-1:]]}

    def _write(self, path: tuple[str, ...], sent: dict[str, Any]) -> dict[str, Any]:
        match path:
            case ("items",):
                item = {"id": str(uuid.uuid4()), "workspaceId": WORKSPACE, **sent}
                self.items[item["id"]] = item
                self.order.append(f"new {sent['type']} {sent['displayName']}")
                return item
            case ("items", item, "updateDefinition"):
                self.items[item] |= sent
                self.order.append(f"changed {self.items[item]['type']} {self.items[item]['displayName']}")
            case ("semanticModels", item, "bindConnection"):
                self.bound.append({self.items[item]["displayName"]: sent["connectionBinding"]["id"]})
            case ("environments", item, "staging", "publish"):
                self.order.append(f"published Environment {self.items[item]['displayName']}")
        return {}

    def text(self, name: str, path: str) -> str:
        [item] = [item for item in self.items.values() if f"{item['type']} {item['displayName']}" == name]
        [part] = [part for part in item["definition"]["parts"] if part["path"] == path]
        return base64.b64decode(part["payload"]).decode()

    def id(self, name: str) -> str:
        [found] = [key for key, item in self.items.items() if f"{item['type']} {item['displayName']}" == name]
        return found


def ok(body: dict[str, Any]) -> dict[str, Any]:
    return {"status_code": 200, "header": {}, "body": body}


class Credential:
    def get_token(self, *_, **__) -> AccessToken:
        claims = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 3600, "oid": "o"}).encode()).decode()
        return AccessToken(f"header.{claims.rstrip('=')}.signature", int(time.time()) + 3600)


@pytest.fixture
def fabric(monkeypatch, tmp_path) -> Fabric:
    """An empty workspace, and the items of the project with a file in the place of the wheel."""
    items = tmp_path / "fabric"
    shutil.copytree(deploy_fabric.ITEMS, items, ignore=shutil.ignore_patterns("CustomLibraries"))
    (items / WHEELS).mkdir()
    (items / WHEELS / "customer_lakehouse-0.1.0-py3-none-any.whl").write_bytes(b"wheel")
    monkeypatch.setattr(deploy_fabric, "ITEMS", items)
    monkeypatch.chdir(tmp_path)  # the tool writes its log into the current folder
    workspace = Fabric()
    monkeypatch.setattr(_fabric_endpoint.FabricEndpoint, "invoke", workspace.invoke)
    return workspace


def test_all_items_arrive_with_the_ids_of_the_workspace(fabric):
    ids = deploy_fabric.deploy(WORKSPACE, Credential(), CONNECTION)
    assert fabric.order == [
        "new Lakehouse customer_lake", "new Environment customer_lakehouse",
        "published Environment customer_lakehouse", "new Notebook load", "new Notebook publish",
        "new SemanticModel Customers", "new Report Customers",
    ]  # fmt: skip
    assert ids == {
        "FABRIC_LAKEHOUSE_ID": fabric.id("Lakehouse customer_lake"),
        "FABRIC_LOAD_NOTEBOOK_ID": fabric.id("Notebook load"),
        "FABRIC_PUBLISH_NOTEBOOK_ID": fabric.id("Notebook publish"),
    }
    lakehouse = fabric.items[fabric.id("Lakehouse customer_lake")]
    assert lakehouse["creationPayload"] == {"enableSchemas": True}, "bronze, silver and gold are schemas"
    where = fabric.text("SemanticModel Customers", "definition/expressions.tmdl")
    assert f'WorkspaceId = "{WORKSPACE}"' in where
    assert f'LakehouseId = "{fabric.id("Lakehouse customer_lake")}"' in where
    notebook = fabric.text("Notebook load", "notebook-content.py")
    assert f'"environmentId": "{fabric.id("Environment customer_lakehouse")}"' in notebook
    assert f'"workspaceId": "{WORKSPACE}"' in notebook
    assert fabric.bound == [{"Customers": CONNECTION}]


def test_a_second_deployment_changes_the_items_and_makes_no_new_ones(fabric):
    first = deploy_fabric.deploy(WORKSPACE, Credential(), None)
    fabric.order.clear()
    assert deploy_fabric.deploy(WORKSPACE, Credential(), None) == first
    assert "changed Notebook load" in fabric.order
    assert not [step for step in fabric.order if step.startswith("new ")]
    assert fabric.bound == [], "without a connection there is nothing to bind"


def test_the_wheel_has_to_be_built_first(fabric):
    shutil.rmtree(deploy_fabric.ITEMS / WHEELS)
    with pytest.raises(deploy_fabric.NotReady, match="make fabric-wheel"):
        deploy_fabric.deploy(WORKSPACE, Credential(), None)
    assert fabric.items == {}
