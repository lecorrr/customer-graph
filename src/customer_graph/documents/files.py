"""PDF and Word files. A page of a PDF without text is a picture and goes to the OCR."""

import io
import zipfile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from pypdf import PageObject, PdfReader
from pypdf.errors import PyPdfError

from customer_graph.documents.ocr import Ocr
from customer_graph.documents.text import Block, DocumentText, Line, UnreadableDocument, blocks_from_lines

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# A scan may carry a stamp or a page number as text, which is not yet a text page.
FEWEST_CHARACTERS = 40
LARGEST_BYTES = 40_000_000
MOST_PAGES = 300


def read_file(content: bytes, mime: str, ocr: Ocr) -> DocumentText:
    if len(content) > LARGEST_BYTES:
        raise UnreadableDocument(f"the file has {len(content):,} bytes, the limit is {LARGEST_BYTES:,}")
    if mime == PDF:
        return _read_pdf(content, ocr)
    if mime == DOCX:
        return _read_docx(content)
    raise UnreadableDocument(f"files of type {mime} cannot be read")


def _read_pdf(content: bytes, ocr: Ocr) -> DocumentText:
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise UnreadableDocument("the PDF is protected by a password")
        if len(reader.pages) > MOST_PAGES:
            raise UnreadableDocument(f"the PDF has {len(reader.pages)} pages, the limit is {MOST_PAGES}")
        pages = {number: _lines(page) for number, page in enumerate(reader.pages, start=1)}
    except PyPdfError as e:
        raise UnreadableDocument(f"damaged PDF: {e}") from e
    pictures = [number for number, lines in pages.items() if sum(len(x.text) for x in lines) < FEWEST_CHARACTERS]
    if pictures:
        pages |= ocr.read(content, pictures)
    blocks = [block for number in sorted(pages) for block in blocks_from_lines(pages[number], number)]
    return DocumentText(tuple(blocks), len(pages))


def _lines(page: PageObject) -> list[Line]:
    """Text with its place and letter size, put together line by line."""
    pieces: list[tuple[float, float, str]] = []

    def visit(text: str, _: list[float], matrix: list[float], __: object, size: float) -> None:
        if text.strip():
            pieces.append((round(matrix[5], 1), size, text))

    page.extract_text(visitor_text=visit)
    lines: list[Line] = []
    height: float | None = None
    for y, size, text in pieces:
        if y == height and lines:
            lines[-1] = Line(f"{lines[-1].text}{text}", max(lines[-1].size, size))
        else:
            lines.append(Line(text, size))
        height = y
    return [Line(" ".join(line.text.split()), line.size) for line in lines]


def _read_docx(content: bytes) -> DocumentText:
    try:
        document = Document(io.BytesIO(content))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as e:
        raise UnreadableDocument(f"damaged Word file: {e}") from e
    blocks = [
        Block(paragraph.text.strip(), is_heading=(paragraph.style.name or "").startswith(("Heading", "Title")))
        for paragraph in document.paragraphs
        if paragraph.text.strip() and paragraph.style is not None
    ]
    # Terms are often set in tables, which python-docx keeps apart from the paragraphs.
    for table in document.tables:
        for row in table.rows:
            cells = " | ".join(cell.text.strip() for cell in row.cells)
            if cells.strip(" |"):
                blocks.append(Block(cells))
    return DocumentText(tuple(blocks), pages=1)
