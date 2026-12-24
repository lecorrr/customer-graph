"""Fixtures shared by the tests: the simulated company, running on a real port."""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from customer_graph.core.directory import AccessRules
from larkmoor.apis import Office, create_app
from larkmoor.world import World, build_world
from tests.databases import db, empty_db

__all__ = ["db", "empty_db"]

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def world() -> World:
    return build_world()


@pytest.fixture(scope="session")
def rules() -> AccessRules:
    return AccessRules.model_validate_json((ROOT / "config" / "access.json").read_text())


@contextmanager
def running(office: Office) -> Iterator[str]:
    """The simulators for an office, on a free port. Gives their address."""
    server = uvicorn.Server(uvicorn.Config(create_app(office), port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise TimeoutError("the simulators did not start")
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
