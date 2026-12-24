"""What a pile of records amounts to, in plain Python. The Spark tables must agree with this."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from customer_graph.core.records import ACCESS, PRESENT


@dataclass(frozen=True)
class Settled:
    body: dict[str, Any]
    readers: frozenset[str]


Row = dict[str, Any]


def landed_rows(root: Path) -> list[Row]:
    """Every record of every batch that has a manifest, oldest batch first."""
    rows = []
    for manifest in sorted(root.glob("batches/*/*/manifest.json"), key=lambda path: path.parent.name):
        for file in json.loads(manifest.read_text())["files"]:
            rows += [json.loads(line) for line in (root / file["path"]).read_text().splitlines()]
    return rows


def settle(rows: Iterable[Row]) -> dict[tuple[str, str, str], Settled]:
    latest: dict[tuple[str, str, str], Row] = {}
    for row in rows:
        name = (row["system"], row["entity"], row["key"])
        if name not in latest or row["changed_at"] >= latest[name]["changed_at"]:
            latest[name] = row
    readers = {
        (system, key): frozenset(json.loads(row["body"])["readers"])
        for (system, entity, key), row in latest.items()
        if entity == ACCESS
    }
    present = {
        (system, key): set(json.loads(row["body"])["keys"])
        for (system, entity, key), row in latest.items()
        if entity == PRESENT
    }
    return {
        (system, entity, key): Settled(json.loads(row["body"]), readers.get((system, row["access"]), frozenset()))
        for (system, entity, key), row in latest.items()
        if entity not in (ACCESS, PRESENT)
        and not row["deleted"]
        and ((system, entity) not in present or key in present[system, entity])
    }
