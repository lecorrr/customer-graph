"""Reads the lakehouse's Delta tables without Spark, from a folder or from OneLake."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

import pyarrow as pa
from deltalake import DeltaTable
from deltalake.exceptions import TableNotFoundError


@dataclass(frozen=True, slots=True)
class Publication:
    """The versions of the gold tables that belong together."""

    id: str
    as_of: datetime
    versions: Mapping[str, int]
    # The newest batch of each system. Its name starts with the time it was fetched.
    last_batches: Mapping[str, str]


class NothingPublished(Exception):
    """Gold has not been built yet."""


class Tables:
    def __init__(self, root: str, options: Callable[[], Mapping[str, str]] | None = None) -> None:
        """``options`` is asked at every read, because an access token does not live long."""
        self.root = root.rstrip("/")
        self._options = options or dict

    def read(
        self, layer: str, table: str, columns: Sequence[str] | None = None, version: int | None = None
    ) -> pa.Table | None:
        """The table, or None if it does not exist yet."""
        try:
            found = DeltaTable(f"{self.root}/{layer}/{table}", version=version, storage_options=dict(self._options()))
        except TableNotFoundError:
            return None
        return found.to_pyarrow_table(columns=list(columns) if columns else None, engine="datafusion")

    def last_publication(self) -> Publication:
        rows = self.read("gold", "publications")
        if rows is None or not rows.num_rows:
            raise NothingPublished("the lakehouse has not published gold tables yet")
        last = max(rows.to_pylist(), key=lambda row: (row["as_of"], json.loads(row["versions"])["nodes"]))
        return Publication(last["id"], last["as_of"], json.loads(last["versions"]), json.loads(last["last_batches"]))
