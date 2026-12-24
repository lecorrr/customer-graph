"""Builds a version of the graph from the gold tables and makes it live if it is complete."""

import hashlib
import json
import logging
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from typing import Any

from falkordb import FalkorDB, Graph

from customer_graph.core.ontology import NODES
from customer_graph.graph.embeddings import Embedder
from customer_graph.graph.versions import PREFIX, NoGraph, Version, Versions
from customer_graph.tables import Publication, Tables

log = logging.getLogger(__name__)

PASSAGE = "Passage"
ROWS_PER_QUERY = 500
LOCK_SECONDS = 1800


class IncompleteGraph(Exception):
    """The graph does not hold what the tables hold. The live version was not touched."""


@dataclass(frozen=True, slots=True)
class Loaded:
    version: Version
    nodes: int
    edges: int
    passages: int
    # Passages whose vector had to be worked out. The others came from the version before.
    embedded: int


def publish_graph(db: FalkorDB, tables: Tables, embedder: Embedder) -> Loaded | None:
    """Gives None if the live version already shows the last publication."""
    with db.connection.lock(f"{PREFIX}:lock", timeout=LOCK_SECONDS, blocking=False):
        publication, versions = tables.last_publication(), Versions(db)
        live = _live(versions)
        if live and live.publication == publication.id and live.embedder == embedder.name:
            return None
        number = max((v.number for v in versions.all()), default=0) + 1
        version = Version(number, publication.id, publication.as_of, publication.last_batches, embedder.name)
        # A run that was interrupted can have left half a graph under this name.
        versions.delete_graph(version)
        loaded = _build(db, version, tables, publication, embedder, live)
        versions.add(version)
        versions.make_live(version)
        log.info("%s is live, %d older versions deleted", version.graph, versions.delete_old())
        return loaded


def _live(versions: Versions) -> Version | None:
    try:
        return versions.live()
    except NoGraph:
        return None


def _build(
    db: FalkorDB, version: Version, tables: Tables, publication: Publication, embedder: Embedder, live: Version | None
) -> Loaded:
    graph = db.select_graph(version.graph)
    nodes, edges = _rows(tables, publication, "nodes"), _rows(tables, publication, "edges")
    passages = _passages(tables, publication)
    _create_nodes(graph, nodes)
    _create_edges(graph, edges)
    embedded = _create_passages(graph, passages, embedder, _known_vectors(db, live, embedder))
    _compare(graph, nodes, edges, len(passages))
    return Loaded(version, len(nodes), len(edges), len(passages), embedded)


def _rows(tables: Tables, publication: Publication, table: str) -> list[dict[str, Any]]:
    found = tables.read("gold", table, version=publication.versions[table])
    if found is None or not found.num_rows:
        raise IncompleteGraph(f"gold holds no {table}")
    rows: list[dict[str, Any]] = found.to_pylist()
    return rows


def _passages(tables: Tables, publication: Publication) -> list[dict[str, Any]]:
    """Each passage with the name of its customer, which the text often leaves out."""
    customers = {row["customer_id"]: row["name"] for row in _rows(tables, publication, "customers")}
    passages = []
    for row in _rows(tables, publication, "passages"):
        customer = customers.get(row["customer_id"], "")
        context = " | ".join(part for part in (customer, row["title"], row["heading"]) if part)
        passages.append(
            {
                "id": row["passage_id"],
                "parent_label": row["parent_label"],
                "parent_id": row["parent_id"],
                "title": row["title"],
                "number": row["number"],
                "page": row["page"],
                "heading": row["heading"],
                "text": row["text"],
                "by_ocr": row["by_ocr"],
                "context": context,
                "customer_id": row["customer_id"],
                "happened_at": _moment(row["happened_at"]),
                "readers": row["readers"],
                "hash": hashlib.sha256(f"{context}\n{row['text']}".encode()).hexdigest()[:16],
            }
        )
    return passages


def _moment(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _create_nodes(graph: Graph, nodes: Iterable[dict[str, Any]]) -> None:
    by_label = defaultdict(list)
    for node in nodes:
        properties = {name: value for name, value in json.loads(node["properties"]).items() if value is not None}
        by_label[node["label"]].append({"id": node["id"], "readers": node["readers"]} | properties)
    if unknown := by_label.keys() - NODES.keys():
        raise IncompleteGraph(f"gold has labels the ontology does not know: {', '.join(sorted(unknown))}")
    for label, rows in by_label.items():
        graph.query(f"CREATE INDEX FOR (n:{label}) ON (n.id)")
        for part in batched(rows, ROWS_PER_QUERY, strict=False):
            graph.query(f"UNWIND $rows AS row CREATE (n:{label}) SET n = row", {"rows": list(part)})


def _create_edges(graph: Graph, edges: Iterable[dict[str, Any]]) -> None:
    groups: defaultdict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for edge in edges:
        row = {"start": edge["start_id"], "end": edge["end_id"], "readers": edge["readers"]}
        groups[edge["type"], edge["start_label"], edge["end_label"]].append(row)
    for (kind, start, end), rows in groups.items():
        create = (
            f"UNWIND $rows AS row MATCH (a:{start} {{id: row.start}}), (b:{end} {{id: row.end}}) "
            f"CREATE (a)-[e:{kind}]->(b) SET e.readers = row.readers"
        )
        for part in batched(rows, ROWS_PER_QUERY, strict=False):
            graph.query(create, {"rows": list(part)})


def _known_vectors(db: FalkorDB, live: Version | None, embedder: Embedder) -> dict[str, list[float]]:
    """Vectors of the live version, by the hash of what was embedded."""
    if live is None or live.embedder != embedder.name:
        return {}
    rows = db.select_graph(live.graph).ro_query(f"MATCH (p:{PASSAGE}) RETURN p.hash, p.embedding").result_set
    return dict(rows)


def _create_passages(
    graph: Graph, passages: Sequence[dict[str, Any]], embedder: Embedder, known: dict[str, list[float]]
) -> int:
    new = {p["hash"]: f"{p['context']}\n{p['text']}" for p in passages if p["hash"] not in known}
    vectors = known | dict(zip(new, embedder.embed(list(new.values())), strict=True))
    create = f"UNWIND $rows AS row CREATE (p:{PASSAGE}) SET p = row.properties SET p.embedding = vecf32(row.embedding)"
    for part in batched(passages, ROWS_PER_QUERY, strict=False):
        rows = [{"properties": _without_nulls(p), "embedding": vectors[p["hash"]]} for p in part]
        graph.query(create, {"rows": rows})
    graph.query(f"CREATE INDEX FOR (p:{PASSAGE}) ON (p.id, p.parent_id, p.customer_id)")
    graph.query(f"CREATE FULLTEXT INDEX FOR (p:{PASSAGE}) ON (p.context, p.text)")
    return len(new)


def _without_nulls(row: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in row.items() if value is not None}


def _compare(graph: Graph, nodes: Iterable[dict[str, Any]], edges: Iterable[dict[str, Any]], passages: int) -> None:
    """An edge to a node that does not exist would be left out without a word, so all are counted."""
    wanted = Counter(node["label"] for node in nodes) + Counter({PASSAGE: passages})
    wanted += Counter(edge["type"] for edge in edges)
    found = dict(_counts(graph, "MATCH (n) RETURN labels(n)[0], count(n)"))
    found |= dict(_counts(graph, "MATCH ()-[e]->() RETURN type(e), count(e)"))
    different = [
        f"{name}: {found.get(name, 0)} of {count}" for name, count in wanted.items() if found.get(name) != count
    ]
    if different:
        raise IncompleteGraph(f"the graph lacks rows: {'; '.join(different)}")


def _counts(graph: Graph, query: str) -> Iterator[tuple[str, int]]:
    yield from (tuple(row) for row in graph.ro_query(query).result_set)
