"""From files, scans and mails to text."""

import io
import os
import shutil

import pytest
from docx import Document
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from customer_graph.documents import (
    Block,
    DocumentText,
    Tesseract,
    UnreadableDocument,
    read_file,
    read_mail,
    split_passages,
)
from customer_graph.documents.files import DOCX, PDF
from customer_graph.documents.passages import LONGEST
from customer_graph.documents.text import Line


class NoOcr:
    """Remembers which pages it was asked for."""

    name = "none"

    def __init__(self) -> None:
        self.asked: list[int] = []

    def read(self, pdf, pages):
        self.asked += pages
        return {page: [Line("Read from a picture, and long enough to count as text.", 10, 0.9)] for page in pages}


def pdf(*pages: list[tuple[str, float]]) -> bytes:
    """Each page is a list of lines with their letter size."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer)
    for lines in pages:
        for number, (text, size) in enumerate(lines):
            canvas.setFont("Helvetica", size)
            canvas.drawString(72, 760 - 20 * number, text)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


TERMS = [
    ("4. Term", 10),
    ("This Agreement runs until 31 January 2027 and is then extended", 10),
    ("by further periods of 12 months.", 10),
    ("5. Fees", 10),
    ("The annual fee is EUR 147,000.", 10),
]


def test_a_pdf_becomes_headings_and_paragraphs():
    text = read_file(pdf([("Master Agreement", 18), *TERMS]), PDF, NoOcr())
    assert [(block.text, block.is_heading) for block in text.blocks] == [
        ("Master Agreement", True),
        ("4. Term", True),
        ("This Agreement runs until 31 January 2027 and is then extended by further periods of 12 months.", False),
        ("5. Fees", True),
        ("The annual fee is EUR 147,000.", False),
    ]  # fmt: skip
    assert (text.pages, text.by_ocr, text.confidence) == (1, False, None)


def test_only_pages_without_text_go_to_the_ocr():
    ocr = NoOcr()
    text = read_file(pdf(TERMS, [("3", 8)], TERMS), PDF, ocr)
    assert ocr.asked == [2], "a page number alone is no text"
    assert text.by_ocr
    assert [block.page for block in text.blocks if block.confidence] == [2]


def protected() -> bytes:
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(pdf(TERMS))))
    writer.encrypt("secret", algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("content", "mime", "reason"),
    [
        (b"%PDF-1.7 and then nothing", PDF, "damaged PDF"),
        (b"", PDF, "damaged PDF"),
        (protected(), PDF, "protected by a password"),
        (pdf(*[[]] * 301), PDF, "301 pages, the limit is 300"),
        (b"PK\x03\x04 not a document", DOCX, "damaged Word file"),
        (b"x" * 40_000_001, PDF, "the limit is 40,000,000"),
        (b"MZ", "application/x-msdownload", "files of type application/x-msdownload cannot be read"),
    ],
    ids=["damaged", "empty", "protected", "long", "word", "large", "program"],
)
def test_a_file_that_cannot_be_read_says_why(content, mime, reason):
    with pytest.raises(UnreadableDocument, match=reason):
        read_file(content, mime, NoOcr())


def test_a_word_file_keeps_its_headings_and_tables():
    document = Document()
    document.add_heading("Service levels", level=1)
    document.add_paragraph("Priority 1 cases are answered within four (4) hours.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Annual fee", "EUR 90,000"
    buffer = io.BytesIO()
    document.save(buffer)
    text = read_file(buffer.getvalue(), DOCX, NoOcr())
    assert text.blocks == (
        Block("Service levels", is_heading=True),
        Block("Priority 1 cases are answered within four (4) hours."),
        Block("Annual fee | EUR 90,000"),
    )


@pytest.mark.parametrize(
    "html",
    [
        "<p>We will deliver it by May.</p><blockquote><p>Old promise</p></blockquote>",
        "<div>We will deliver it by May.</div><div id='divRplyFwdMsg'><p>Old promise</p></div>",
        "<p>We will deliver it by May.</p><div class='gmail_quote'>Old promise</div>",
        "<p>We will deliver it by May.</p><p>On Mon, 3 Aug 2026, Ada wrote:</p><p>Old promise</p>",
        "<p>We will deliver it by May.</p><p>-----Original Message-----</p><p>Old promise</p>",
        "<head><title>Old promise</title></head><style>Old {}</style><p>We will deliver it&nbsp;by May.</p>",
    ],
)
def test_only_the_new_part_of_a_mail_is_read(html):
    assert [block.text for block in read_mail(html).blocks] == ["We will deliver it by May."]


blocks = st.lists(
    st.builds(
        Block,
        text=st.text(st.sampled_from("ab .!"), min_size=1, max_size=3000).filter(str.strip),
        page=st.integers(1, 5),
        confidence=st.none() | st.floats(0, 1),
    ),
    max_size=8,
)


@given(blocks)
def test_cutting_into_passages_loses_nothing_and_keeps_them_short(blocks):
    passages = split_passages(DocumentText(tuple(blocks), 1))
    assert "".join("".join(p.text.split()) for p in passages) == "".join("".join(b.text.split()) for b in blocks)
    assert [p.number for p in passages] == list(range(len(passages)))
    # Paragraphs are joined with a line break, which is not counted.
    assert all(len(p.text) <= LONGEST + p.text.count("\n") for p in passages)


def test_a_passage_keeps_its_heading_and_is_trusted_as_far_as_its_worst_part():
    text = DocumentText(
        (
            Block("Agreement", 1, is_heading=True),
            Block("Term", 1, is_heading=True),
            Block("Good.", 1, confidence=0.9),
            Block("Bad.", 2, confidence=0.4),
            Block("Fees", 2, is_heading=True),
            Block("EUR 5.", 2),
        ),
        2,
    )
    first, second = split_passages(text)
    assert (first.heading, first.text, first.page, first.confidence) == ("Agreement / Term", "Good.\nBad.", 1, 0.4)
    assert (second.heading, second.page, second.confidence) == ("Fees", 2, None)


@pytest.fixture(scope="module")
def tesseract() -> Tesseract:
    if not shutil.which("tesseract"):
        if os.environ.get("CI"):
            pytest.fail("the pipeline has no Tesseract")
        pytest.skip("Tesseract is not installed")
    return Tesseract()


def test_a_scanned_page_is_read_with_its_numbers(tesseract):
    image = Image.new("L", (1654, 2339), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSans.ttf", 32)
    for number, line in enumerate(["The annual fee is EUR 147,000 and falls", "due on 31 January 2027."]):
        draw.text((180, 300 + 60 * number), line, font=font, fill=0)
    for x in range(100, 1500, 97):
        draw.point([(x, 700), (x, 316)], fill=0)
    buffer = io.BytesIO()
    image.save(buffer, "PDF", resolution=200)
    text = read_file(buffer.getvalue(), PDF, tesseract)
    assert text.blocks[0].text == "The annual fee is EUR 147,000 and falls due on 31 January 2027."
    assert text.confidence > 0.8
