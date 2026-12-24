"""Batches of records. A batch counts from the moment its manifest is written, which happens last,
so a run that dies half-way leaves nothing the next step would read."""

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict

from customer_graph.core.records import Record, System
from customer_graph.landing.stores import FileStore

BATCHES = "batches"
# Spark skips files whose name starts with an underscore, so this one has none.
MANIFEST = "manifest.json"
CONTENT = "content"


class LandedFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    entity: str
    path: str
    rows: int
    sha256: str


class Manifest(BaseModel):
    model_config = ConfigDict(frozen=True)

    system: System
    batch_id: str
    created_at: datetime
    # Where the next run of this connector continues.
    cursor: dict[str, str]
    files: tuple[LandedFile, ...]

    @property
    def rows(self) -> int:
        return sum(file.rows for file in self.files)


class Batch:
    """Collects the records of one run, one file per kind of record."""

    def __init__(self, store: FileStore, system: System, batch_id: str) -> None:
        self.system = system
        self.batch_id = batch_id
        self._store = store
        self._lines: dict[str, list[str]] = defaultdict(list)

    def add(self, record: Record) -> None:
        if record.system is not self.system:
            raise ValueError(f"a {record.system} record does not belong in a {self.system} batch")
        self._lines[record.entity].append(record.to_line())

    def add_all(self, records: Iterable[Record]) -> None:
        for record in records:
            self.add(record)

    def write(self) -> tuple[LandedFile, ...]:
        files = []
        for entity, lines in sorted(self._lines.items()):
            content = ("\n".join(lines) + "\n").encode()
            path = f"{BATCHES}/{self.system}/{self.batch_id}/{entity}.jsonl"
            self._store.write(path, content)
            digest = hashlib.sha256(content).hexdigest()
            files.append(LandedFile(entity=entity, path=path, rows=len(lines), sha256=digest))
        return tuple(files)


class Landing:
    def __init__(self, store: FileStore) -> None:
        self.store = store

    def last_manifest(self, system: System) -> Manifest | None:
        folder = f"{BATCHES}/{system}"
        for batch_id in reversed(self.store.list_folders(folder)):
            path = f"{folder}/{batch_id}/{MANIFEST}"
            if self.store.exists(path):
                return Manifest.model_validate_json(self.store.read(path))
        return None

    def last_cursor(self, system: System) -> dict[str, str]:
        manifest = self.last_manifest(system)
        return dict(manifest.cursor) if manifest else {}

    def open_batch(self, system: System, now: datetime) -> Batch:
        """Batch names sort by time. A second batch in the same second would hide the first."""
        batch_id = now.astimezone(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        previous = self.last_manifest(system)
        if previous and batch_id <= previous.batch_id:
            raise ValueError(f"batch {batch_id} of {system} is not newer than {previous.batch_id}")
        return Batch(self.store, system, batch_id)

    def commit(self, batch: Batch, cursor: Mapping[str, str], now: datetime) -> Manifest:
        manifest = Manifest(
            system=batch.system,
            batch_id=batch.batch_id,
            created_at=now,
            cursor=dict(cursor),
            files=batch.write(),
        )
        path = f"{BATCHES}/{batch.system}/{batch.batch_id}/{MANIFEST}"
        self.store.write(path, manifest.model_dump_json(indent=1).encode())
        return manifest

    def content_path(self, *identity: str) -> str:
        """Where a downloaded file is kept. The same version of the same file has the same path."""
        name = hashlib.sha256("|".join(identity).encode()).hexdigest()
        return f"{CONTENT}/{name[:2]}/{name}"
