"""The text of a document, in blocks that know their page and how sure the reader was."""

from collections.abc import Iterable
from dataclasses import dataclass
from statistics import fmean


@dataclass(frozen=True, slots=True)
class Block:
    """A heading or a paragraph. ``confidence`` is that of the OCR, from 0 to 1."""

    text: str
    page: int | None = None
    is_heading: bool = False
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class DocumentText:
    blocks: tuple[Block, ...]
    pages: int

    @property
    def by_ocr(self) -> bool:
        return any(block.confidence is not None for block in self.blocks)

    @property
    def confidence(self) -> float | None:
        scores = [block.confidence for block in self.blocks if block.confidence is not None]
        return round(fmean(scores), 3) if scores else None

    @property
    def characters(self) -> int:
        return sum(len(block.text) for block in self.blocks)


@dataclass(frozen=True, slots=True)
class Line:
    text: str
    # Height of the letters in points; headings are set larger than the text around them.
    size: float
    confidence: float | None = None


class UnreadableDocument(Exception):
    """The file is damaged, protected, or of a kind nobody here can read."""


def blocks_from_lines(lines: Iterable[Line], page: int) -> list[Block]:
    """Joins the lines of a page into paragraphs. A numbered line or one in larger letters is a
    heading, and a bullet starts a new paragraph."""
    lines = [line for line in lines if line.text.strip()]
    if not lines:
        return []
    usual = sorted(line.size for line in lines)[len(lines) // 2]
    blocks: list[Block] = []
    open_lines: list[Line] = []

    def close() -> None:
        if open_lines:
            blocks.append(_joined(open_lines, page, is_heading=False))
            open_lines.clear()

    for line in lines:
        if _is_heading(line, usual):
            close()
            blocks.append(_joined([line], page, is_heading=True))
            continue
        if line.text.lstrip().startswith(("•", "- ", "* ")):
            close()
        open_lines.append(line)
    close()
    return blocks


def _is_heading(line: Line, usual: float) -> bool:
    text = line.text.strip()
    if len(text) > 80 or text.endswith((".", ",", ";", ":")):
        return False
    number, _, rest = text.partition(" ")
    numbered = number.rstrip(".").replace(".", "").isdigit() and number.endswith(".") and rest[:1].isupper()
    return numbered or line.size > usual * 1.07


def _joined(lines: list[Line], page: int, is_heading: bool) -> Block:
    text = " ".join(line.text.strip() for line in lines).lstrip("•*- ")
    scores = [line.confidence for line in lines if line.confidence is not None]
    return Block(text, page, is_heading, round(fmean(scores), 3) if scores else None)
