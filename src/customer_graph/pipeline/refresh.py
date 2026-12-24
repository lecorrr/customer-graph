"""One refresh: fetch what changed, load it, read new documents, and publish.

A system that does not answer does not stop the others. Its data stays as it was, the report names
it, and whoever asks sees how old it is."""

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

from customer_graph.landing import Landing
from customer_graph.reading import DocumentReader, ReadingReport, Sites, unread_documents
from customer_graph.sources import Source, SourceError, collect
from customer_graph.tables import Tables

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Fetched:
    records: dict[str, int] = field(default_factory=dict)
    # The systems that did not answer, and why.
    failed: dict[str, str] = field(default_factory=dict)


def fetch(sources: Sequence[Source], landing: Landing, now: datetime) -> Fetched:
    """All systems side by side. Each lands its own batch, so none waits for another."""
    result = Fetched()
    with ThreadPoolExecutor(max(1, len(sources))) as pool:
        running = {source.system: pool.submit(collect, source, landing, now) for source in sources}
    for system, batch in running.items():
        try:
            result.records[system] = batch.result().rows
        except SourceError as e:
            log.error("%s was not fetched: %s", system, e)
            result.failed[system] = str(e)
    log.info("fetched %s", ", ".join(f"{count} records from {name}" for name, count in result.records.items()))
    return result


def read_documents(
    tables: Tables, landing: Landing, reader: DocumentReader, sites: Sites, own_domain: str, now: datetime
) -> ReadingReport:
    """Reads what is new or was read by an older method."""
    unread = unread_documents(tables, sites, own_domain, reader.readers)
    log.info("%d documents have to be read", len(unread))
    return reader.run(unread, landing, now) if unread else ReadingReport()
