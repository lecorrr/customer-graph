"""The graph as one person sees it. Whoever answers questions gets this and never the whole graph."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from math import log
from typing import Any, Literal

from falkordb import FalkorDB
from redis.exceptions import RedisError, ResponseError

from customer_graph.core.cypher import GuardedQuery, guard, may_read
from customer_graph.graph.embeddings import Embedder
from customer_graph.graph.versions import Version, Versions

QUERY_TIMEOUT_MS = 5000
type Ranking = Literal["meaning", "words"]
RANKINGS: tuple[Ranking, ...] = ("meaning", "words")
# Reciprocal rank fusion. With the usual 60, a passage that is somewhere in both rankings beats one
# that leads in a single one. Measured on the development half of evals/search.py.
FUSION = 5
CANDIDATES = 40
PASSAGE_FIELDS = (
    "p.id, p.parent_label, p.parent_id, p.title, p.number, p.page, p.heading, p.text, p.by_ocr, p.customer_id, "
    "p.happened_at, p.readers"
)
WORD = re.compile(r"\w+")
# Words that stand in nearly every question and say nothing about its subject.
COMMON = """a about all an and any are as at be been by can did do does for from has have how i in is it its me of on
or our that the their them there they this to was we were what when which who why will with would you"""


class GraphFailed(Exception):
    """The database did not answer the query. The message is safe to show."""


class LeakPrevented(Exception):
    """A result held something this person may not read. A bug, never a user's mistake."""


@dataclass(frozen=True, slots=True)
class Rows:
    columns: tuple[str, ...]
    # For a column with the ids of nodes, their label.
    labels: tuple[str | None, ...]
    values: tuple[tuple[Any, ...], ...]
    # There were more rows than are given here.
    is_cut_off: bool

    def as_dicts(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columns, row, strict=True)) for row in self.values]


@dataclass(frozen=True, slots=True)
class FoundPassage:
    id: str
    parent_label: str
    parent_id: str
    title: str
    number: int
    page: int | None
    heading: str | None
    text: str
    # Read from a scan, so a letter can be wrong here and there.
    by_ocr: bool
    customer_id: str | None
    happened_at: str | None


@lru_cache(maxsize=1000)
def _checked(query: str, given: frozenset[str]) -> GuardedQuery:
    """A query of our own, checked when it is first asked and then remembered. The pages ask the same
    few all day. Nobody's rights are in it: they are added each time it runs."""
    return guard(query, given)


@dataclass(frozen=True, slots=True)
class PersonalGraph:
    """One person's view of one version. A question is answered from a single version, even if a
    newer one is published meanwhile."""

    version: Version
    # The ids of the person and of all their groups.
    me: frozenset[str]
    _db: FalkorDB = field(repr=False)
    _embedder: Embedder = field(repr=False)

    def ask(self, query: str | GuardedQuery) -> Rows:
        """Runs a query that went through the guard. Text goes through it here."""
        return self._answer(guard(query) if isinstance(query, str) else query, {})

    def ask_own(self, query: str, **values: object) -> Rows:
        """Runs a query that stands in this code. It says ``$name`` where one of the ``values`` belongs.
        With a value in it, each value would make it another text, to be checked and remembered."""
        return self._answer(_checked(query, frozenset(values)), values)

    def ask_all(self, query: str, **values: object) -> list[dict[str, Any]]:
        """Every row of a query of our own that is sorted and has no limit, page by page."""
        rows: list[dict[str, Any]] = []
        while page := self.ask_own(f"{query} SKIP {len(rows)}", **values):
            rows += page.as_dicts()
            if not page.is_cut_off:
                break
        return rows

    def search(
        self, text: str, customer_id: str | None = None, limit: int = 8, rankings: Sequence[Ranking] = RANKINGS
    ) -> list[FoundPassage]:
        """The passages that fit best by meaning and by words, among those the person may read.

        What the person may read is decided first and ranked afterwards. The other way round, the
        best hits could all be somebody else's, and nothing would be found."""
        rank_by = {"meaning": self._by_meaning, "words": self._by_words}
        scores: dict[str, float] = {}
        for ranking in rankings:
            for rank, passage_id in enumerate(rank_by[ranking](text, customer_id), start=1):
                scores[passage_id] = scores.get(passage_id, 0.0) + 1 / (FUSION + rank)
        return self._read(_best(scores, limit))

    def read_document(self, parent_id: str, start: int = 0, count: int = 20) -> list[FoundPassage]:
        """Passages of one document in their order."""
        where = f"p.parent_id = $parent AND p.number >= $start AND {may_read('p')}"
        query = f"MATCH (p:Passage) WHERE {where} RETURN {PASSAGE_FIELDS} ORDER BY p.number LIMIT $count"
        return self._passages(query, {"parent": parent_id, "start": start, "count": count})

    def _answer(self, guarded: GuardedQuery, values: Mapping[str, object]) -> Rows:
        rows = self._run(guarded.text, {**guarded.parameters, **values})
        shown = tuple(tuple(row) for row in rows[: guarded.limit])
        return Rows(guarded.columns, guarded.labels, shown, len(rows) > guarded.limit)

    def _by_meaning(self, text: str, customer_id: str | None) -> list[str]:
        # Compares with every passage the person may read. An index would rank before it filters.
        query = (
            f"MATCH (p:Passage) WHERE {may_read('p')}{_of(customer_id)} "
            "WITH p, vec.cosineDistance(p.embedding, vecf32($vector)) AS distance "
            "RETURN p.id ORDER BY distance, p.id LIMIT $count"
        )
        vector = self._embedder.embed([text])[0]
        rows = self._run(query, {"vector": vector, "customer": customer_id, "count": CANDIDATES})
        return [passage_id for (passage_id,) in rows]

    def _by_words(self, text: str, customer_id: str | None) -> list[str]:
        """A word counts the more, the fewer passages hold it (the weights of BM25).

        Only passages this person may read are counted. The scores of the index itself know all of
        them, so they would let hidden documents move the order, and the name of the customer,
        which stands beside each of their passages, would beat every other word."""
        words = sorted({word for word in WORD.findall(text.lower()) if word not in COMMON.split()})
        among = f"{may_read('p')}{_of(customer_id)}"
        values = {"words": words, "customer": customer_id}
        [[total]] = self._run(f"MATCH (p:Passage) WHERE {among} RETURN count(p)", values)
        # The words hold only letters and digits, so nothing in them is an operator of the search.
        query = (
            "UNWIND $words AS word CALL db.idx.fulltext.queryNodes('Passage', word) YIELD node AS p "
            f"WITH word, p WHERE {among} RETURN word, collect(p.id)"
        )
        scores: dict[str, float] = {}
        # In a fixed order: sums of fractions differ in the last digit with it, and that would decide a tie.
        for _, holders in sorted(self._run(query, values)):
            weight = log(1 + (total - len(holders) + 0.5) / (len(holders) + 0.5))
            for passage_id in holders:
                scores[passage_id] = scores.get(passage_id, 0.0) + weight
        return _best(scores, CANDIDATES)

    def _read(self, passage_ids: Sequence[str]) -> list[FoundPassage]:
        query = f"MATCH (p:Passage) WHERE p.id IN $ids AND {may_read('p')} RETURN {PASSAGE_FIELDS}"
        found = {passage.id: passage for passage in self._passages(query, {"ids": list(passage_ids)})}
        return [found[passage_id] for passage_id in passage_ids]

    def _passages(self, query: str, parameters: dict[str, Any]) -> list[FoundPassage]:
        found = []
        for *values, readers in self._run(query, parameters):
            # The query has already left out what is not for this person. If one day it does not,
            # this stops the text before a model or a page gets it.
            if self.me.isdisjoint(readers):
                raise LeakPrevented(f"the search returned {values[0]}, which this person may not read")
            found.append(FoundPassage(*values))
        return found

    def _run(self, query: str, parameters: dict[str, Any]) -> list[list[Any]]:
        graph = self._db.select_graph(self.version.graph)
        try:
            rows: list[list[Any]] = graph.ro_query(
                query, parameters | {"me": sorted(self.me)}, timeout=QUERY_TIMEOUT_MS
            ).result_set
        except ResponseError as e:
            if "timed out" in str(e).lower():
                raise GraphFailed("the query took too long; ask for less at once") from e
            raise GraphFailed(f"the database refused the query: {e}") from e
        except RedisError as e:
            raise GraphFailed("the graph database does not answer") from e
        return rows


class Graphs:
    """Opens a person's view of the live version."""

    def __init__(self, db: FalkorDB, embedder: Embedder) -> None:
        self._db = db
        self._embedder = embedder

    def for_person(self, ids: Sequence[str] | frozenset[str]) -> PersonalGraph:
        """``ids`` come from a checked token: the person's own and those of all their groups."""
        try:
            version = Versions(self._db).live()
        except RedisError as e:
            raise GraphFailed("the graph database does not answer") from e
        if version.embedder != self._embedder.name:
            raise GraphFailed(f"the graph was built with {version.embedder}, this process uses {self._embedder.name}")
        return PersonalGraph(version, frozenset(ids), self._db, self._embedder)


def _best(scores: Mapping[str, float], limit: int) -> list[str]:
    return sorted(scores, key=lambda passage_id: (-scores[passage_id], passage_id))[:limit]


def _of(customer_id: str | None) -> str:
    return " AND p.customer_id = $customer" if customer_id else ""
