"""The text somebody wrote in an e-mail, without the older messages quoted below it."""

import re
from html.parser import HTMLParser

from customer_graph.documents.text import Block, DocumentText

BREAKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "table", "ul", "ol", "hr"}
HIDDEN = {"style", "script", "head", "title"}
# Where Outlook, Gmail and Apple Mail put the message that is being answered.
QUOTE_MARKS = ("divrplyfwdmsg", "appendonsend", "gmail_quote", "moz-cite-prefix", "yahoo_quoted")
QUOTE_HEADERS = re.compile(
    r"^(?:-{2,} ?(?:original message|forwarded message).*|on .{6,80} wrote:|from: .+)$", re.IGNORECASE
)


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paragraphs: list[str] = [""]
        self.is_quote = False
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        marks = " ".join(value or "" for name, value in attrs if name in ("id", "class")).casefold()
        if tag == "blockquote" or any(mark in marks for mark in QUOTE_MARKS):
            self.is_quote = True
        if tag in HIDDEN:
            self._hidden += 1
        if tag in BREAKS:
            self.paragraphs.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        if tag in BREAKS:
            self.paragraphs.append("")

    def handle_data(self, data: str) -> None:
        if not self._hidden and not self.is_quote:
            self.paragraphs[-1] += data


def read_mail(html: str) -> DocumentText:
    """Everything after the first sign of a quoted message is left out: it was read when it was new,
    and reading it again would count every promise twice."""
    parser = _Text()
    parser.feed(html)
    parser.close()
    blocks = []
    for paragraph in parser.paragraphs:
        text = " ".join(paragraph.split())
        if QUOTE_HEADERS.match(text):
            break
        if text:
            blocks.append(Block(text))
    return DocumentText(tuple(blocks), pages=1)
