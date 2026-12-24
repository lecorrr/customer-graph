"""Reads the Power BI model and its report, as far as the tests need them."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

ITEMS = Path(__file__).resolve().parents[1] / "fabric"
MODEL = ITEMS / "Customers.SemanticModel" / "definition"
PAGES = ITEMS / "Customers.Report" / "definition" / "pages"

NAME = r"('(?:[^']|'')+'|\w+)"


@dataclass(slots=True)
class ModelTable:
    entity: str = ""
    columns: dict[str, tuple[str, str]] = field(default_factory=dict)
    """Column in the lakehouse and type, for each title."""
    measures: dict[str, str] = field(default_factory=dict)


def plain(name: str) -> str:
    return name[1:-1].replace("''", "'") if name.startswith("'") else name


def model_tables() -> dict[str, ModelTable]:
    tables = {}
    for file in sorted((MODEL / "tables").glob("*.tmdl")):
        text = file.read_text()
        table = ModelTable(entity=_only(rf"\n\t+entityName: {NAME}", text))
        for title, body in re.findall(rf"\n\tcolumn {NAME}((?:\n\t\t.*)*)", text):
            table.columns[plain(title)] = (
                _only(r"\n\t\tsourceColumn: (\w+)", body),
                _only(r"\n\t\tdataType: (\w+)", body),
            )
        for title, formula in re.findall(rf"\n\tmeasure {NAME} = (.*)", text):
            table.measures[plain(title)] = formula
        tables[plain(_only(rf"\ntable {NAME}", f"\n{text}"))] = table
    return tables


def row_filters() -> dict[str, str]:
    role = (MODEL / "roles" / "Reader.tmdl").read_text()
    return {plain(name): rule for name, rule in re.findall(rf"\n\ttablePermission {NAME} = (.*)", role)}


def shown_fields() -> Iterator[tuple[str, str, str, str]]:
    """Visual, "Column" or "Measure", table and name of everything that the report shows."""
    for file in sorted(PAGES.glob("*/visuals/*/visual.json")):
        for part in _every_dict(json.loads(file.read_text())):
            for kind in part.keys() & {"Column", "Measure"}:
                asked = part[kind]
                yield file.parent.name, kind, asked["Expression"]["SourceRef"]["Entity"], asked["Property"]


def _every_dict(value: object) -> Iterator[dict[str, dict]]:
    if isinstance(value, dict):
        yield value
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _every_dict(item)


def _only(pattern: str, text: str) -> str:
    found = re.findall(pattern, text)
    assert len(found) == 1, (pattern, found, text[:80])
    return found[0]
