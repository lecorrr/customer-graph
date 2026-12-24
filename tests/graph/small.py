"""A graph small enough to know by heart. It is written as gold tables and published like the real one."""

import json
import re
import zlib
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake

from customer_graph.tables import Tables

SALES, SUPPORT, LEGAL = "group-sales", "group-support", "group-legal"
EVERYBODY = (SALES, SUPPORT, LEGAL)
AS_OF = datetime(2026, 12, 14, 6, tzinfo=UTC)
NODES = pa.schema(
    {"label": pa.string(), "id": pa.string(), "properties": pa.string(), "readers": pa.list_(pa.string())}
)
EDGES = pa.schema(
    [(name, pa.string()) for name in ("type", "start_label", "start_id", "end_label", "end_id")]
    + [("readers", pa.list_(pa.string()))]
)
PASSAGES = pa.schema(
    [(name, pa.string()) for name in ("passage_id", "parent_label", "parent_id", "title", "heading", "text")]
    + [("number", pa.int32()), ("page", pa.int32()), ("by_ocr", pa.bool_()), ("customer_id", pa.string())]
    + [("happened_at", pa.timestamp("us", "UTC")), ("readers", pa.list_(pa.string()))]
)
CUSTOMERS = pa.schema({"customer_id": pa.string(), "name": pa.string()})
PUBLICATIONS = pa.schema(
    [
        ("id", pa.string()),
        ("as_of", pa.timestamp("us", "UTC")),
        ("versions", pa.string()),
        ("last_batches", pa.string()),
    ]
)


class WordEmbedder:
    """Texts with the same words are close to each other. That is all a test needs."""

    name = "words"
    dimensions = 64

    def __init__(self) -> None:
        self.embedded: list[str] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.embedded += texts
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        vector = [0.01] * self.dimensions
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % self.dimensions] += 1.0
        return vector


class SmallGold:
    def __init__(self, root: Path) -> None:
        self._root = root
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self.passages: list[dict[str, Any]] = []

    def node(self, label: str, key: str, readers: Sequence[str] = EVERYBODY, **properties: Any) -> None:
        row = {"label": label, "id": key, "properties": json.dumps(properties), "readers": list(readers)}
        self.nodes.append(row)

    def edge(self, start: str, kind: str, end: str, readers: Sequence[str] = EVERYBODY) -> None:
        """Ends are written like ``Case/CS1``."""
        (start_label, start_id), (end_label, end_id) = (part.split("/", 1) for part in (start, end))
        row = {"type": kind, "start_label": start_label, "start_id": start_id, "end_label": end_label, "end_id": end_id}
        self.edges.append(row | {"readers": list(readers)})

    def passage(self, parent: str, number: int, text: str, readers: Sequence[str] = EVERYBODY, **more: Any) -> None:
        label, key = parent.split("/", 1)
        row: dict[str, Any] = {
            "passage_id": f"{key}#{number}", "parent_label": label, "parent_id": key, "title": key, "heading": None,
            "text": text, "number": number, "page": 1, "by_ocr": False, "customer_id": None, "happened_at": AS_OF,
            "readers": list(readers),
        }  # fmt: skip
        self.passages.append(row | more)

    def publish(self, name: str) -> Tables:
        customers = [
            {"customer_id": node["id"], "name": json.loads(node["properties"])["name"]}
            for node in self.nodes
            if node["label"] == "Customer"
        ]
        tables = {
            "nodes": (NODES, self.nodes), "edges": (EDGES, self.edges), "passages": (PASSAGES, self.passages),
            "customers": (CUSTOMERS, customers),
        }  # fmt: skip
        versions = {}
        reader = Tables(str(self._root))
        for table, (schema, rows) in tables.items():
            path = f"{self._root}/gold/{table}"
            write_deltalake(path, pa.Table.from_pylist(rows, schema), mode="overwrite")
            versions[table] = _version(path)
        row = {
            "id": name, "as_of": AS_OF, "versions": json.dumps(versions),
            "last_batches": json.dumps({"salesforce": "20261214T060000Z"}),
        }  # fmt: skip
        write_deltalake(f"{self._root}/gold/publications", pa.Table.from_pylist([row], PUBLICATIONS), mode="append")
        return reader


def _version(path: str) -> int:
    return DeltaTable(path).version()


def example(root: Path) -> SmallGold:
    """Two customers. Sales knows the prices, support the cases, legal the contracts."""
    gold = SmallGold(root)
    gold.node("Customer", "C-1", name="Norrland Liv", country="Sweden", tier=1, origin="salesforce/Account/001A")
    gold.node("Customer", "C-2", name="Alpen Vita", country="Austria", tier=2, origin="salesforce/Account/001B")
    gold.node("Person", "ada", name="Ada Lindqvist", title="Account Executive", email="ada@larkmoor.example")
    gold.node("Opportunity", "O-1", (SALES,), name="Renewal", kind="Renewal", is_open=True, close_date="2027-02-01",
              stage="Negotiation", origin="salesforce/Opportunity/006A")  # fmt: skip
    gold.node("Price", "price-1", (SALES,), amount=349000.0, currency="EUR")
    gold.node("Contract", "LM-1", (LEGAL,), ends_on="2027-01-31", last_notice_day="2026-11-02", notice_days=90,
              annual_fee=349000.0, currency="EUR")  # fmt: skip
    gold.node("Document", "doc-1", (LEGAL,), title="Agreement LM-1", kind="contract", url="https://files.example/1")
    gold.node("Case", "CS1", (SUPPORT,), subject="Premium is wrong", priority=1, is_open=True, state="Open",
              opened_at="2026-12-10T08:00:00Z", origin="servicenow/sn_customerservice_case/77")  # fmt: skip
    gold.node("Case", "CS2", (SUPPORT,), subject="Login fails", priority=3, is_open=False, state="Closed")
    gold.node("Issue", "POL-1", (SUPPORT, SALES), summary="Rounding", status="Open", origin="jira/POL-1")
    gold.node("RiskSignal", "risk-1", (SUPPORT,), kind="urgent case open", points=10, text="Case CS1 is open.")
    gold.node("RiskSignal", "risk-2", (SALES,), kind="renewal moved", points=15, text="The renewal moved twice.")
    for start, kind, end, readers in (
        ("Person/ada", "OWNS", "Customer/C-1", EVERYBODY),
        ("Opportunity/O-1", "FOR_CUSTOMER", "Customer/C-1", (SALES,)),
        ("Opportunity/O-1", "PRICED_AT", "Price/price-1", (SALES,)),
        ("Contract/LM-1", "WITH_CUSTOMER", "Customer/C-1", (LEGAL,)),
        ("Contract/LM-1", "WRITTEN_IN", "Document/doc-1", (LEGAL,)),
        ("Case/CS1", "RAISED_BY", "Customer/C-1", (SUPPORT,)),
        ("Case/CS2", "RAISED_BY", "Customer/C-2", (SUPPORT,)),
        ("Case/CS1", "CAUSED_BY", "Issue/POL-1", (SUPPORT,)),
        ("RiskSignal/risk-1", "THREATENS", "Customer/C-1", (SUPPORT,)),
        ("RiskSignal/risk-2", "THREATENS", "Customer/C-1", (SALES,)),
        ("RiskSignal/risk-1", "BASED_ON", "Case/CS1", (SUPPORT,)),
        ("RiskSignal/risk-2", "BASED_ON", "Opportunity/O-1", (SALES,)),
    ):
        gold.edge(start, kind, end, readers)
    contract = "The Customer may end this Agreement by giving ninety (90) days' written notice before the term ends."
    gold.passage("Document/doc-1", 0, contract, (LEGAL,), customer_id="C-1", title="Agreement LM-1")
    gold.passage("Document/doc-1", 1, "The Fee is EUR 349,000 per year.", (LEGAL,), customer_id="C-1", page=2)
    gold.passage("Case/CS1", 0, "The premium is wrong since the last release.", (SUPPORT,), customer_id="C-1")
    gold.passage("Issue/POL-1", 0, "Premium rounding differs between offer and policy.", (SUPPORT, SALES))
    return gold
