"""Fetching and the steps of the lakehouse, when things go wrong."""

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

from customer_graph.core.records import Record, System
from customer_graph.landing import Landing, LocalStore
from customer_graph.pipeline import FabricLakehouse, LocalLakehouse, StepFailed, fetch
from customer_graph.sources import Api, SourceError

NOW = datetime(2026, 12, 14, 6, tzinfo=UTC)


class Two:
    system = System.JIRA

    def fetch(self, cursor, now):
        for key in ("POL-1", "POL-2"):
            yield Record(self.system, "issue", key, now, access="project/POL", body={"summary": key})

    def next_cursor(self):
        return {"updated": "today"}


class Down(Two):
    system = System.CLARI

    def fetch(self, cursor, now):
        yield from super().fetch(cursor, now)
        raise SourceError("GET /export: 503")


def test_a_system_that_is_down_does_not_stop_the_others(tmp_path):
    landing = Landing(LocalStore(tmp_path))
    result = fetch([Down(), Two()], landing, NOW)
    assert result.records == {"jira": 2}
    assert result.failed == {"clari": "GET /export: 503"}
    assert landing.last_cursor(System.JIRA) == {"updated": "today"}
    assert landing.last_manifest(System.CLARI) is None, "half a batch does not count"


def fabric(*states: dict) -> tuple[FabricLakehouse, list[httpx2.Request], list[float]]:
    """Fabric's job scheduler with the given answers to the question how the job is doing."""
    asked, waited, left = [], [], list(states)

    def answer(request: httpx2.Request) -> httpx2.Response:
        asked.append(request)
        if request.method == "POST":
            return httpx2.Response(202, headers={"Location": "https://api.fabric.example/v1/jobs/instances/7"})
        return httpx2.Response(200, json=left.pop(0))

    http = httpx2.Client(transport=httpx2.MockTransport(answer), base_url="https://api.fabric.example")
    place = SimpleNamespace(workspace="ws", lakehouse="lh", load_notebook="n1", publish_notebook="n2")
    lakehouse = FabricLakehouse(Api(http), place, "larkmoor.example", ("Contracts", "Legal"), waited.append)
    return lakehouse, asked, waited


def test_a_notebook_in_fabric_is_started_and_waited_for():
    lakehouse, asked, waited = fabric({"status": "InProgress"}, {"status": "Completed"})
    lakehouse.publish(NOW)
    start = asked[0]
    assert start.url.path == "/v1/workspaces/ws/notebooks/n2/jobs/execute/instances"
    assert start.url.params["beta"] == "false"
    # As in RunNotebookWithParameters.json of Microsoft's fabric-rest-api-specs.
    assert json.loads(start.content) == {
        "parameters": [
            {"name": "workspace", "value": "ws", "type": "Text"},
            {"name": "lakehouse", "value": "lh", "type": "Text"},
            {"name": "now", "value": "2026-12-14T06:00:00+00:00", "type": "Text"},
            {"name": "own_domain", "value": "larkmoor.example", "type": "Text"},
            {"name": "customer_sites", "value": '["Contracts", "Legal"]', "type": "Text"},
        ],
        "executionData": {"compute": "Spark"},
    }
    assert [request.url.path for request in asked[1:]] == ["/v1/jobs/instances/7"] * 2
    assert len(waited) == 2


@pytest.mark.parametrize("status", ["Failed", "Cancelled", "Deduped"])
def test_a_notebook_that_fails_stops_the_refresh(status):
    lakehouse, _, _ = fabric({"status": status, "failureReason": {"message": "out of memory"}})
    with pytest.raises(StepFailed, match=f"'load' ended as {status}: .*out of memory"):
        lakehouse.load()


def test_a_notebook_that_never_ends_is_given_up():
    lakehouse, _, waited = fabric(*[{"status": "InProgress"}] * 240)
    with pytest.raises(StepFailed, match="did not finish within 3600 seconds"):
        lakehouse.load()
    assert sum(waited) == 3600


def test_a_local_step_that_fails_shows_what_it_said(tmp_path: Path):
    batch = tmp_path / "batches" / "jira" / "20261214T060000Z"
    batch.mkdir(parents=True)
    (batch / "manifest.json").write_text(json.dumps({"files": "not a list"}))
    with pytest.raises(StepFailed, match=r"(?s)the lakehouse step 'nonsense' failed:.*invalid choice"):
        LocalLakehouse(tmp_path, "larkmoor.example", ())._run("nonsense")
