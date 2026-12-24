"""A lake of its own for every test, over one Spark session for all of them."""

import gc
import json
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from customer_lakehouse.lake import Lake, local_session

type Land = Callable[..., None]


@pytest.fixture
def lake(tmp_path: Path) -> Iterator[Lake]:
    yield Lake(local_session(cores=2), str(tmp_path / "tables"), str(tmp_path / "files"))
    gc.collect()


@pytest.fixture
def land(lake: Lake) -> Land:
    """Writes a batch the way the connectors do. Rows are (entity, key, day, body or None, access)."""

    def write(batch_id: str, *rows: tuple, system: str = "jira", promised: int | None = None) -> None:
        folder = f"batches/{system}/{batch_id}"
        path = f"{folder}/{uuid.uuid4().hex}.jsonl"
        lines = [
            row
            if isinstance(row, str)
            else json.dumps(
                {
                    "system": system, "entity": row[0], "key": row[1], "changed_at": f"2026-12-{row[2]:02}T00:00:00Z",
                    "deleted": row[3] is None, "body": json.dumps(row[3] or {}), "access": row[4] if row[4:] else None,
                }
            )
            for row in rows
        ]  # fmt: skip
        target = Path(lake.files, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("".join(f"{line}\n" for line in lines))
        manifest = {"system": system, "batch_id": batch_id, "files": [{"path": path, "rows": promised or len(rows)}]}
        Path(lake.files, folder, "manifest.json").write_text(json.dumps(manifest))

    return write
