"""The shape every connector has, and the one way they are run."""

from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Protocol

from customer_graph.core.records import Record, System
from customer_graph.landing import Landing, Manifest

Cursor = dict[str, str]


class Source(Protocol):
    @property
    def system(self) -> System: ...

    def fetch(self, cursor: Mapping[str, str], now: datetime) -> Iterator[Record]:
        """Everything that changed since ``cursor``. Sending a record twice is fine, missing one
        is not."""

    def next_cursor(self) -> Cursor:
        """Where to continue. Valid once ``fetch`` has been read to the end."""


def collect(source: Source, landing: Landing, now: datetime) -> Manifest:
    batch = landing.open_batch(source.system, now)
    batch.add_all(source.fetch(landing.last_cursor(source.system), now))
    return landing.commit(batch, source.next_cursor(), now)
