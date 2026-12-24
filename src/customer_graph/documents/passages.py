"""Cuts a document into passages along its own headings. A passage is what the search finds, what
the model reads and what an answer cites."""

import re
from dataclasses import dataclass

from customer_graph.documents.text import Block, DocumentText

LONGEST = 1200


@dataclass(frozen=True, slots=True)
class Passage:
    number: int
    page: int | None
    heading: str | None
    text: str
    confidence: float | None = None


def split_passages(document: DocumentText) -> tuple[Passage, ...]:
    passages: list[Passage] = []
    heading: str | None = None
    held: list[Block] = []

    def close() -> None:
        nonlocal held
        if held:
            scores = [block.confidence for block in held if block.confidence is not None]
            text = "\n".join(block.text for block in held)
            # The least certain paragraph decides how far the passage can be trusted.
            passages.append(Passage(len(passages), held[0].page, heading, text, min(scores, default=None)))
        held = []

    for block in document.blocks:
        if block.is_heading:
            close()
            # A title directly above the first heading would otherwise be lost.
            if heading and (not passages or passages[-1].heading != heading):
                heading = f"{heading} / {block.text}" if not passages else block.text
            else:
                heading = block.text
            continue
        for part in _parts(block):
            if held and sum(len(b.text) for b in held) + len(part.text) > LONGEST:
                close()
            held.append(part)
    close()
    return tuple(passages)


def _parts(block: Block) -> list[Block]:
    """A paragraph longer than a passage is cut between sentences, or anywhere if it has none."""
    if len(block.text) <= LONGEST:
        return [block]
    texts = [""]
    for sentence in re.split(r"(?<=[.!?])\s+", block.text):
        for start in range(0, len(sentence), LONGEST):
            piece = sentence[start : start + LONGEST]
            if len(texts[-1]) + len(piece) + 1 > LONGEST:
                texts.append(piece)
            else:
                texts[-1] = f"{texts[-1]} {piece}".strip()
    return [Block(text, block.page, confidence=block.confidence) for text in texts if text]
