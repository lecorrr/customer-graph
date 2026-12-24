"""Starting the PySpark steps: on this machine as a program, in Fabric as notebooks."""

import json
import logging
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

from customer_graph.sources import Api

log = logging.getLogger(__name__)

LOCAL_TIMEOUT_SECONDS = 1800
FABRIC_TIMEOUT_SECONDS = 3600
POLL_SECONDS = 15


class StepFailed(Exception):
    """A step of the lakehouse did not succeed. What was published before stays in use."""


class Lakehouse(Protocol):
    def load(self) -> None:
        """New batches into bronze and silver."""

    def publish(self, now: datetime) -> None:
        """Loads what is new once more, then builds gold as of ``now``, if it passes its checks."""


class LocalLakehouse:
    """Spark runs as a program of its own, so this process never holds a JVM."""

    def __init__(self, data: Path, own_domain: str, customer_sites: tuple[str, ...]) -> None:
        self._data = data
        self._company = ["--own-domain", own_domain]
        for site in customer_sites:
            self._company += ["--customer-site", site]

    def load(self) -> None:
        self._run("load")

    def publish(self, now: datetime) -> None:
        self._run("publish", "--now", now.isoformat(), *self._company)

    def _run(self, step: str, *options: str) -> None:
        command = [sys.executable, "-m", "customer_lakehouse.cli", step, "--data", str(self._data), *options]
        done = subprocess.run(  # noqa: S603 - our own program with our own settings
            command, capture_output=True, text=True, timeout=LOCAL_TIMEOUT_SECONDS, check=False
        )
        if done.returncode:
            raise StepFailed(f"the lakehouse step '{step}' failed:\n{done.stderr.strip()[-2000:]}")
        log.info("lakehouse %s: %s", step, done.stdout.strip())


class FabricPlace(Protocol):
    """Ids of a workspace in Fabric and of the items in it."""

    @property
    def workspace(self) -> str: ...
    @property
    def lakehouse(self) -> str: ...
    @property
    def load_notebook(self) -> str: ...
    @property
    def publish_notebook(self) -> str: ...


class FabricLakehouse:
    """Runs the notebooks through Fabric's job scheduler and waits for them."""

    def __init__(
        self,
        api: Api,
        place: FabricPlace,
        own_domain: str,
        customer_sites: tuple[str, ...],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api = api
        self._place = place
        self._company = {"own_domain": own_domain, "customer_sites": json.dumps(customer_sites)}
        self._sleep = sleep

    def load(self) -> None:
        self._run("load", self._place.load_notebook, {})

    def publish(self, now: datetime) -> None:
        self._run("publish", self._place.publish_notebook, {"now": now.isoformat(), **self._company})

    def _run(self, step: str, notebook: str, parameters: dict[str, str]) -> None:
        parameters = {"workspace": self._place.workspace, "lakehouse": self._place.lakehouse, **parameters}
        place = f"/v1/workspaces/{self._place.workspace}/notebooks/{notebook}/jobs/execute/instances"
        values = [{"name": name, "value": value, "type": "Text"} for name, value in parameters.items()]
        # The release version of this call has to be asked for until April 2028.
        started = self._api.post(f"{place}?beta=false", {"parameters": values, "executionData": {"compute": "Spark"}})
        job = started.headers["Location"]
        for _ in range(FABRIC_TIMEOUT_SECONDS // POLL_SECONDS):
            self._sleep(POLL_SECONDS)
            state = self._api.get_json(job)
            match state["status"]:
                case "Completed":
                    return
                case "Failed" | "Cancelled" | "Deduped" as status:
                    raise StepFailed(f"the notebook for '{step}' ended as {status}: {state.get('failureReason')}")
        raise StepFailed(f"the notebook for '{step}' did not finish within {FABRIC_TIMEOUT_SECONDS} seconds")
