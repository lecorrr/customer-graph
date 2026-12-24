"""Turns a paper into a PDF, a scan or a Word document. The same paper gives the same bytes."""

import io
import time
import zipfile

import numpy as np
import pypdfium2
from docx import Document
from PIL import Image, ImageFilter
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from larkmoor.world.papers import Paper

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
STYLES = {
    "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=17, leading=22, spaceAfter=10),
    "heading": ParagraphStyle("heading", fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=9, spaceAfter=3),
    "text": ParagraphStyle("text", fontName="Helvetica", fontSize=10.5, leading=15, alignment=TA_JUSTIFY),
    "item": ParagraphStyle("item", fontName="Helvetica", fontSize=10.5, leading=15, leftIndent=12),
}  # fmt: skip
SCAN_DPI = 170


def to_pdf(paper: Paper) -> bytes:
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, margin=22 * mm, title=paper.title, author="Larkmoor Software Ltd", invariant=1
    )
    story = [Paragraph(paper.title, STYLES["title"])]
    for block in paper.blocks:
        text = f"• {block.text}" if block.kind == "item" else block.text
        story.append(Paragraph(text.replace("&", "&amp;"), STYLES[block.kind]))
    document.build([*story, Spacer(1, 4 * mm)])
    return buffer.getvalue()


def to_scan(paper: Paper, seed: int) -> bytes:
    """The PDF printed, put on the scanner a little crooked, and saved as pictures without text."""
    rng = np.random.default_rng(seed)
    pages = []
    for page in pypdfium2.PdfDocument(to_pdf(paper)):
        image = page.render(scale=SCAN_DPI / 72, grayscale=True).to_pil().convert("L")
        image = image.rotate(float(rng.uniform(-0.8, 0.8)), resample=Image.Resampling.BICUBIC, fillcolor=250)
        image = image.filter(ImageFilter.GaussianBlur(float(rng.uniform(0.5, 0.9))))
        noisy = np.asarray(image, dtype=np.float32) + rng.normal(0, 11, (image.height, image.width))
        specks = rng.random(noisy.shape) < 0.0004
        noisy[specks] = 60
        pages.append(Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8)))
    buffer = io.BytesIO()
    # Pillow writes the current time into a PDF unless it is told another one.
    fixed = time.gmtime(1_767_225_600)
    pages[0].save(
        buffer, "PDF", save_all=True, append_images=pages[1:], resolution=SCAN_DPI, quality=62,
        creationDate=fixed, modDate=fixed,
    )  # fmt: skip
    return buffer.getvalue()


def to_docx(paper: Paper) -> bytes:
    document = Document()
    document.add_heading(paper.title, level=1)
    for block in paper.blocks:
        if block.kind == "heading":
            document.add_heading(block.text, level=2)
        else:
            document.add_paragraph(block.text, style="List Bullet" if block.kind == "item" else None)
    buffer = io.BytesIO()
    document.save(buffer)
    return _without_times(buffer.getvalue())


def _without_times(archive: bytes) -> bytes:
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(archive)) as source,
        zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for name in source.namelist():
            target.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), source.read(name), zipfile.ZIP_DEFLATED)
    return buffer.getvalue()
