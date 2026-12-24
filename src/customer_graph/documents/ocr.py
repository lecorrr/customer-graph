"""Reading pictures of pages: with Tesseract on this machine, or with Azure Document Intelligence."""

import os
import statistics
import threading
from collections import defaultdict
from collections.abc import Iterator, Sequence
from typing import Any, Protocol

import pypdfium2
import pytesseract
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from PIL import Image, ImageFilter

from customer_graph.documents.text import Line, UnreadableDocument

DPI = 200
POINTS = 72
TIMEOUT_SECONDS = 60
# PDFium may be called by one thread at a time. Tesseract runs as a program of its own.
_PDFIUM = threading.Lock()


class Ocr(Protocol):
    @property
    def name(self) -> str:
        """Kept with every text it produced: another engine means reading again."""

    def read(self, pdf: bytes, pages: Sequence[int]) -> dict[int, list[Line]]:
        """The lines of the given pages, counted from 1."""


class Tesseract:
    def __init__(self, languages: str = "eng") -> None:
        self._languages = languages
        self.name = f"tesseract {pytesseract.get_tesseract_version()} {languages}"
        # Several pages are read side by side. With threads of its own as well, each Tesseract waits
        # for the others and a page takes a minute instead of two seconds.
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")

    def read(self, pdf: bytes, pages: Sequence[int]) -> dict[int, list[Line]]:
        return {number: self._read_page(image) for number, image in _pictures(pdf, pages)}

    def _read_page(self, image: Image.Image) -> list[Line]:
        # Specks from the scanner look like dots and commas. Without them the share of wrong characters
        # on our scans falls from 3.3 to 0.2 percent. A higher resolution made no difference.
        clean = image.filter(ImageFilter.MedianFilter(3))
        try:
            words = pytesseract.image_to_data(
                clean, lang=self._languages, output_type=pytesseract.Output.DICT, timeout=TIMEOUT_SECONDS
            )
        except RuntimeError as e:  # how pytesseract reports both a timeout and a failed run
            raise UnreadableDocument(f"the OCR gave up: {e}") from e
        lines: dict[tuple[int, int, int], list[int]] = defaultdict(list)
        for index, text in enumerate(words["text"]):
            if text.strip() and float(words["conf"][index]) >= 0:
                place = (words["block_num"][index], words["par_num"][index], words["line_num"][index])
                lines[place].append(index)
        return [
            Line(
                text=" ".join(words["text"][index] for index in found),
                size=statistics.median(words["height"][index] for index in found) * POINTS / DPI,
                confidence=round(statistics.fmean(float(words["conf"][index]) for index in found) / 100, 3),
            )
            for _, found in sorted(lines.items())
        ]


def _pictures(pdf: bytes, pages: Sequence[int]) -> Iterator[tuple[int, Image.Image]]:
    for number in pages:
        with _PDFIUM:
            document = pypdfium2.PdfDocument(pdf)
            try:
                image = document[number - 1].render(scale=DPI / POINTS, grayscale=True).to_pil().copy()
            finally:
                document.close()
        yield number, image


class DocumentIntelligence:
    """The layout model of Azure Document Intelligence. It also reads handwriting."""

    name = "azure prebuilt-layout"

    def __init__(self, client: DocumentIntelligenceClient) -> None:
        self._client = client

    def read(self, pdf: bytes, pages: Sequence[int]) -> dict[int, list[Line]]:
        wanted = ",".join(str(page) for page in pages)
        request = AnalyzeDocumentRequest(bytes_source=pdf)
        result = self._client.begin_analyze_document("prebuilt-layout", request, pages=wanted).result()
        read = {}
        for page in result.pages:
            words = page.words or []
            read[page.page_number] = [
                Line(line.content, self._height(line.polygon), self._confidence(line.spans, words))
                for line in page.lines or []
            ]
        return read

    @staticmethod
    def _height(polygon: list[float] | None) -> float:
        """The polygon lists the corners as x, y, x, y, in inches for a PDF."""
        return (polygon[7] - polygon[1]) * POINTS if polygon else 0.0

    @staticmethod
    def _confidence(spans: list[Any], words: list[Any]) -> float:
        inside = [
            word.confidence
            for word in words
            if any(span.offset <= word.span.offset < span.offset + span.length for span in spans)
        ]
        return round(statistics.fmean(inside), 3) if inside else 0.0
