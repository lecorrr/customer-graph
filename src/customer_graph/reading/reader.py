"""Turns files and mails into text, passages and checked findings, and lands them like any source."""

import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

from customer_graph.core.records import Record, System
from customer_graph.documents import (
    DocumentText,
    Ocr,
    Passage,
    UnreadableDocument,
    read_file,
    read_mail,
    split_passages,
)
from customer_graph.landing import FileStore, Landing
from customer_graph.reading.checks import CheckedTerms, check_terms, is_supported_concern, is_supported_promise
from customer_graph.reading.seen import Finder, FinderFailed, Reading, SeenConcern, SeenPromise
from customer_graph.reading.unread import Unread

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Found:
    text: DocumentText
    passages: tuple[Passage, ...]
    terms: CheckedTerms | None = None
    promises: tuple[SeenPromise, ...] = ()
    concerns: tuple[SeenConcern, ...] = ()
    # What the finder claimed and the text does not say.
    refused: tuple[str, ...] = ()


@dataclass(slots=True)
class ReadingReport:
    read: int = 0
    # Damaged or protected files, and documents the finder gave no answer for. Tried again next time.
    failed: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)


class DocumentReader:
    def __init__(self, store: FileStore, ocr: Ocr, finder: Finder) -> None:
        self._store = store
        self._ocr = ocr
        self._finder = finder

    @property
    def readers(self) -> str:
        return f"{self._ocr.name} | {self._finder.name}"

    def run(self, documents: list[Unread], landing: Landing, now: datetime, workers: int = 4) -> ReadingReport:
        """Reads the documents and lands them as one batch."""
        report = ReadingReport()
        batch = landing.open_batch(System.READING, now)
        with ThreadPoolExecutor(workers) as pool:
            for unread, found in zip(documents, pool.map(self._try, documents), strict=True):
                if isinstance(found, str):
                    report.failed.append(f"{unread.document}: {found}")
                    continue
                batch.add_all(self._records(unread, found, now))
                report.read += 1
                report.refused += [f"{unread.document}: {problem}" for problem in found.refused]
        for problem in (*report.failed, *report.refused):
            log.warning("reading: %s", problem)
        if report.read:
            landing.commit(batch, {}, now)
        return report

    def _try(self, unread: Unread) -> Found | str:
        """One bad document must not stop the others, so here its problem is an answer."""
        try:
            return self.read(unread)
        except (UnreadableDocument, FinderFailed) as e:
            return str(e)

    def read(self, unread: Unread) -> Found:
        if unread.mime is None:
            text = read_mail(unread.content)
        else:
            text = read_file(self._store.read(unread.content), unread.mime, self._ocr)
        passages = split_passages(text)
        if unread.kind == "other" or not passages:
            return Found(text, passages)
        reading = Reading(unread.document, unread.title, unread.kind, passages)
        if unread.kind == "contract":
            terms = check_terms(unread.title, passages, self._finder.terms(reading))
            return Found(text, passages, terms=terms, refused=tuple(terms.refused))
        if unread.kind == "their mail":
            concerns = self._finder.concerns(reading)
            kept = tuple(c for c in concerns if is_supported_concern(passages, c))
            return Found(text, passages, concerns=kept, refused=_refused(concerns, kept))
        promises = self._finder.promises(reading)
        made = tuple(p for p in promises if is_supported_promise(passages, p))
        return Found(text, passages, promises=made, refused=_refused(promises, made))

    def _records(self, unread: Unread, found: Found, now: datetime) -> Iterator[Record]:
        """Who may read them follows from the file or the mail, so the access entry is its own."""
        common = {"document": unread.document, "version": unread.version}
        finder = {**common, "found_by": self._finder.name}

        def record(entity: str, key: str, body: dict[str, object]) -> Record:
            return Record(System.READING, entity, key, now, access=unread.document, body=body)

        text = found.text
        about = {"pages": text.pages, "characters": text.characters, "by_ocr": text.by_ocr}
        yield record("document", unread.document, {**common, **about, "confidence": text.confidence})
        for passage in found.passages:
            body = {
                "number": passage.number, "page": passage.page, "heading": passage.heading, "text": passage.text,
                "confidence": passage.confidence,
            }  # fmt: skip
            yield record("passage", f"{unread.document}#{passage.number}", {**common, **body})
        if found.terms and "contract" in found.terms.values:
            values = {name: _plain(value) for name, value in found.terms.values.items()}
            yield record("terms", unread.document, {**finder, **values, "passages": found.terms.passages})
        for number, seen in enumerate((*found.promises, *found.concerns)):
            entity = "promise" if isinstance(seen, SeenPromise) else "concern"
            yield record(entity, f"{unread.document}#{number}", {**finder, **seen.model_dump(mode="json")})


def _refused(
    seen: list[SeenPromise] | list[SeenConcern], kept: tuple[SeenPromise | SeenConcern, ...]
) -> tuple[str, ...]:
    return tuple(f"not in the text: {item.quote[:80]!r}" for item in seen if item not in kept)


def _plain(value: object) -> object:
    """Numbers and days as text: JSON has no exact decimals, and the lakehouse casts both."""
    return value if isinstance(value, (int, list)) else str(value)
