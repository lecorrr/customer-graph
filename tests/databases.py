"""A FalkorDB that belongs to the tests alone. TEST_FALKORDB_URL says where it is."""

import os
from collections.abc import Iterator

import pytest
from falkordb import FalkorDB

from customer_graph.graph.versions import PREFIX


@pytest.fixture(scope="session")
def empty_db() -> FalkorDB:
    url = os.environ.get("TEST_FALKORDB_URL")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("TEST_FALKORDB_URL is not set in the pipeline")
        pytest.skip("set TEST_FALKORDB_URL to an empty FalkorDB; 'make test-db' starts one")
    db = FalkorDB.from_url(url)
    if db.connection.dbsize():
        pytest.fail(f"{url} is not empty. The tests would delete what is in it, so they do not start.")
    return db


@pytest.fixture
def db(empty_db: FalkorDB) -> Iterator[FalkorDB]:
    yield empty_db
    for key in empty_db.connection.scan_iter(f"{PREFIX}*"):
        empty_db.connection.delete(key)
