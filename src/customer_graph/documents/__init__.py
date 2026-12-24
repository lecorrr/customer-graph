"""Text and passages from files and e-mails."""

from customer_graph.documents.files import DOCX, PDF, read_file
from customer_graph.documents.mail import read_mail
from customer_graph.documents.ocr import DocumentIntelligence, Ocr, Tesseract
from customer_graph.documents.passages import Passage, split_passages
from customer_graph.documents.text import Block, DocumentText, UnreadableDocument

__all__ = [
    "DOCX",
    "PDF",
    "Block",
    "DocumentIntelligence",
    "DocumentText",
    "Ocr",
    "Passage",
    "Tesseract",
    "UnreadableDocument",
    "read_file",
    "read_mail",
    "split_passages",
]
