"""Where a person can look a claim up. Links are built here from configured addresses, never by the
model, so an answer cannot lead anybody anywhere else."""

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from urllib.parse import quote

from customer_graph.assistant.answer import Claim, ShownEvidence, SourceLink
from customer_graph.assistant.evidence import Evidence, EvidenceLog
from customer_graph.core.cypher import literal
from customer_graph.core.ontology import BASED_ON_ENDS, NODES
from customer_graph.graph import PersonalGraph

# The property a record is best known by. Without one its id has to do.
TITLES = {
    "Customer": "name", "Person": "name", "Contact": "name", "Product": "name", "Release": "name", "Issue": "summary",
    "Opportunity": "name", "Case": "subject", "Commitment": "feature", "Document": "title", "RiskSignal": "text",
}  # fmt: skip
# These were worked out here and have no address. The edges lead to the records behind them.
BEHIND = {
    "Contract": ("WRITTEN_IN", ("Document",)),
    "Commitment": ("RECORDED_IN", ("Document",)),
    "LateAnswer": ("TO_CASE", ("Case",)),
    "RiskSignal": ("BASED_ON", BASED_ON_ENDS),
}

type Record = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Links:
    """The addresses people use, which can differ from those of the APIs."""

    salesforce: str | None = None
    jira: str | None = None
    servicenow: str | None = None

    def to(self, origin: str | None) -> str | None:
        """``origin`` names a record like ``salesforce/Account/001…`` or ``jira/POL-1042``."""
        system, _, record = (origin or "").partition("/")
        kind, _, key = record.rpartition("/")
        if not key:
            return None
        key, kind = quote(key, safe=""), quote(kind, safe="")
        match system:
            case "salesforce" if self.salesforce:
                return f"{self.salesforce}/lightning/r/{kind}/{key}/view"
            case "jira" if self.jira:
                return f"{self.jira}/browse/{key}"
            case "servicenow" if self.servicenow:
                return f"{self.servicenow}/{kind}.do?sys_id={key}"
        return None


def shown_evidence(
    graph: PersonalGraph, links: Links, evidence: EvidenceLog, claims: Iterable[Claim]
) -> list[ShownEvidence]:
    """What the claims cite, in the order they cite it."""
    cited = list(dict.fromkeys(citation.evidence for claim in claims for citation in claim.citations))
    found = [evidence[key] for key in cited]
    sources = look_up(graph, links, {record for item in found for record in item.records})
    return [_shown(item, sources) for item in found]


def _shown(item: Evidence, sources: Mapping[Record, list[SourceLink]]) -> ShownEvidence:
    passage = item.passage
    return ShownEvidence(
        id=item.id,
        text=item.text,
        row=dict(item.row) if item.row is not None else None,
        query=item.query,
        title=passage.title if passage else None,
        page=passage.page if passage else None,
        date=passage.happened_at[:10] if passage and passage.happened_at else None,
        sources=links_of(item.records, sources),
    )


def links_of(records: Iterable[Record], sources: Mapping[Record, list[SourceLink]]) -> list[SourceLink]:
    """Each address once, although several records can rest on the same document."""
    links = {(link.label, link.id): link for record in records for link in sources.get(record, [])}
    return list(links.values())


def look_up(graph: PersonalGraph, links: Links, records: Iterable[Record]) -> dict[Record, list[SourceLink]]:
    """Title and address of each record. One that was worked out here leads to the records behind it."""
    by_label = defaultdict(set)
    for label, key in records:
        by_label[label].add(key)
    sources: dict[Record, list[SourceLink]] = {}
    for label, keys in by_label.items():
        if label in BEHIND:
            behind = _records_behind(graph, label, keys)
            found = look_up(graph, links, {record for several in behind.values() for record in several})
            sources |= {(label, key): links_of(several, found) for key, several in behind.items()}
        else:
            sources |= {(label, link.id): [link] for link in _own_links(graph, links, label, keys)}
    return sources


def _own_links(graph: PersonalGraph, links: Links, label: str, keys: Iterable[str]) -> Iterator[SourceLink]:
    properties = NODES[label].properties
    title = TITLES.get(label, "id")
    place = "origin" if "origin" in properties else "url" if "url" in properties else "id"
    query = f"MATCH (n:{label}) WHERE n.id IN {_listed(keys)} RETURN n.id AS id, n.{title} AS title, n.{place} AS place"
    for row in graph.ask_all(f"{query} ORDER BY id"):
        where = row["place"]
        url = links.to(where) if place == "origin" else _web_address(where) if place == "url" else None
        yield SourceLink(label=label, id=row["id"], title=str(row["title"] or row["id"]), url=url)


def _records_behind(graph: PersonalGraph, label: str, keys: Iterable[str]) -> dict[str, list[Record]]:
    kind, ends = BEHIND[label]
    behind = defaultdict(list)
    for end in ends:
        path = f"MATCH (n:{label})-[:{kind}]->(r:{end}) WHERE n.id IN {_listed(keys)}"
        for row in graph.ask_all(f"{path} RETURN n.id AS id, r.id AS record ORDER BY id, record"):
            behind[row["id"]].append((end, row["record"]))
    return behind


def _listed(keys: Iterable[str]) -> str:
    return f"[{', '.join(literal(key) for key in sorted(keys))}]"


def _web_address(url: str | None) -> str | None:
    """Addresses come from the systems. Anything a browser would run instead of open is left out."""
    return url if url and url.startswith(("https://", "http://")) else None
