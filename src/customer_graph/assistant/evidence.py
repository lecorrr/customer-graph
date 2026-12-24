"""Everything the tools returned in one conversation, numbered, so that a claim can point at it."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from customer_graph.graph import FoundPassage, Rows


@dataclass(frozen=True, slots=True)
class Evidence:
    id: str
    # What a claim is compared with, and what the page shows.
    text: str
    # Label and id of the records it comes from.
    records: tuple[tuple[str, str], ...]
    # For a passage of a document: where it stands. None for a row or a calculation.
    passage: FoundPassage | None = None
    # For a row: its values, and the question to the graph that gave it.
    row: Mapping[str, Any] | None = None
    query: str | None = None


class EvidenceLog:
    def __init__(self) -> None:
        self._found: dict[str, Evidence] = {}

    def __getitem__(self, key: str) -> Evidence:
        return self._found[key]

    def __contains__(self, key: str) -> bool:
        return key in self._found

    def __iter__(self) -> Iterator[Evidence]:
        return iter(self._found.values())

    def add_rows(self, rows: Rows, query: str, about: tuple[str, str] | None = None) -> dict[str, dict[str, Any]]:
        """The rows as the model gets them: each under its evidence id, without empty values.
        ``about`` is a record they all belong to."""
        shown = {}
        for values in rows.values:
            row = {name: _plain(value) for name, value in zip(rows.columns, values, strict=True) if value is not None}
            records = [(label, str(value)) for label, value in zip(rows.labels, values, strict=True) if label and value]
            records += [about] if about else []
            text = "; ".join(f"{name}: {value}" for name, value in row.items())
            shown[self._add(text, records, row=row, query=" ".join(query.split()))] = row
        return shown

    def add_passage(self, passage: FoundPassage) -> dict[str, Any]:
        key = self._add(passage.text, [(passage.parent_label, passage.parent_id)], passage=passage)
        about = {
            "evidence": key,
            "document": passage.parent_id,
            "title": passage.title,
            "date": passage.happened_at[:10] if passage.happened_at else None,
            "page": passage.page,
            "heading": passage.heading,
            "text": passage.text,
        }
        return {name: value for name, value in about.items() if value is not None}

    def add_calculation(self, text: str) -> str:
        return self._add(text, [])

    def _add(
        self,
        text: str,
        records: Sequence[tuple[str, str]],
        passage: FoundPassage | None = None,
        row: Mapping[str, Any] | None = None,
        query: str | None = None,
    ) -> str:
        key = f"E{len(self._found) + 1}"
        self._found[key] = Evidence(key, text, tuple(dict.fromkeys(records)), passage, row, query)
        return key


def _plain(value: Any) -> Any:
    """The database keeps every amount as a float; 349000.0 is shown as 349000."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return [_plain(item) for item in value] if isinstance(value, list) else value
