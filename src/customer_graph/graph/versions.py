"""The versions of the graph. Each refresh builds a new one beside the live one, and one entry in a
small graph of its own says which is live. The version before stays: for questions that are still
running, and as the way back."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from falkordb import FalkorDB
from redis.exceptions import ResponseError

# Every key starts like this, so that the reading user can be limited to them.
PREFIX = "customers"
REGISTRY = f"{PREFIX}:versions"
VERSIONS_KEPT = 2


class NoGraph(Exception):
    """There is no version that could answer."""


@dataclass(frozen=True, slots=True)
class Version:
    number: int
    # Which publication of the gold tables it shows, and the moment that describes.
    publication: str
    as_of: datetime
    last_batches: Mapping[str, str]
    embedder: str

    @property
    def graph(self) -> str:
        return f"{PREFIX}:{self.number}"


class Versions:
    """Everything is asked with queries, so the reading user needs no other command."""

    def __init__(self, db: FalkorDB) -> None:
        self._db = db
        self._registry = db.select_graph(REGISTRY)

    def live(self) -> Version:
        found = self._find("MATCH (v:Version) WHERE v.is_live RETURN v.record")
        if not found:
            raise NoGraph("no graph has been published yet; run 'customer-graph refresh'")
        return found[0]

    def all(self) -> list[Version]:
        """Oldest first."""
        return self._find("MATCH (v:Version) RETURN v.record ORDER BY v.number")

    def add(self, version: Version) -> None:
        record = {
            "publication": version.publication,
            "as_of": version.as_of.isoformat(),
            "last_batches": dict(version.last_batches),
            "embedder": version.embedder,
        }
        self._registry.query(
            "CREATE (:Version {number: $number, record: $record, is_live: false})",
            {"number": version.number, "record": json.dumps({"number": version.number} | record)},
        )

    def make_live(self, version: Version) -> None:
        self._registry.query("MATCH (v:Version) SET v.is_live = (v.number = $number)", {"number": version.number})

    def delete_old(self) -> int:
        """Keeps the live version and the one before it."""
        live = self.live().number
        keep = {v.number for v in self.all() if v.number <= live}
        keep = set(sorted(keep)[-VERSIONS_KEPT:])
        old = [v for v in self.all() if v.number not in keep]
        for version in old:
            self._registry.query("MATCH (v:Version {number: $number}) DELETE v", {"number": version.number})
            self.delete_graph(version)
        return len(old)

    def delete_graph(self, version: Version) -> None:
        if version.graph in self._db.list_graphs():
            self._db.select_graph(version.graph).delete()

    def roll_back(self) -> Version:
        """Makes the version before the live one live again."""
        live = self.live()
        earlier = [v for v in self.all() if v.number < live.number]
        if not earlier:
            raise NoGraph("there is no earlier version to go back to")
        self.make_live(earlier[-1])
        return earlier[-1]

    def _find(self, query: str) -> list[Version]:
        try:
            rows = self._registry.ro_query(query).result_set
        except ResponseError as e:
            if "empty key" not in str(e).lower():
                raise
            return []
        records = [json.loads(row[0]) for row in rows]
        return [Version(**record | {"as_of": datetime.fromisoformat(record["as_of"])}) for record in records]
