"""Holds the files of the Power BI report and the Fabric items against Microsoft's published schemas.

    python scripts/check_report.py <a clone of github.com/microsoft/json-schemas>

Every file names its schema by an address, and the clone has the same folders as the addresses."""

import json
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator
from referencing import Registry, Resource

ADDRESS = "https://developer.microsoft.com/json-schemas/"
ITEMS = Path(__file__).resolve().parents[1] / "fabric"


def main(schemas: Path) -> int:
    def fetch(address: str) -> Resource[Any]:
        return Resource.from_contents(json.loads((schemas / address.removeprefix(ADDRESS)).read_text("utf-8-sig")))

    registry: Registry[Any] = Registry(retrieve=fetch)  # type: ignore[call-arg]  # attrs takes it by this name
    checked, wrong = 0, 0
    for file in sorted(ITEMS.rglob("*")):
        if not file.is_file() or file.suffix not in {"", ".json", ".pbir", ".pbism"}:
            continue
        content = json.loads(file.read_text())
        address = content.get("$schema") if isinstance(content, dict) else None
        if address is None:
            continue
        checked += 1
        for problem in Draft7Validator({"$ref": address}, registry=registry).iter_errors(content):
            wrong += 1
            print(f"{file.relative_to(ITEMS)}: {problem.json_path}: {problem.message[:300]}", file=sys.stderr)
    print(f"{checked} files checked, {wrong} problems")
    return 1 if wrong or not checked else 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
