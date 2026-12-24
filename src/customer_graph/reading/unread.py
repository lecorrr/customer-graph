"""Which files and mails still have to be read.

A document's version is made from its content and from everything that reads it. While neither
changes it is not read again: a new permission costs nothing, a better prompt reads all anew."""

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from customer_graph.reading.seen import Kind
from customer_graph.tables import Tables

# Raise it when the code here or in ``documents`` reads something differently.
METHOD = 3


@dataclass(frozen=True, slots=True)
class Sites:
    """Which SharePoint sites hold contracts and which hold notes of what was agreed."""

    contracts: frozenset[str]
    notes: frozenset[str]

    def kind_of(self, site: str) -> Kind:
        if site in self.contracts:
            return "contract"
        return "notes" if site in self.notes else "other"


@dataclass(frozen=True, slots=True)
class Unread:
    """``content`` is where a file's bytes lie in the landing store, or the HTML of a mail."""

    document: str
    version: str
    title: str
    kind: Kind
    content: str
    # Only files have one.
    mime: str | None = None


def unread_documents(tables: Tables, sites: Sites, own_domain: str, readers: str) -> list[Unread]:
    """``readers`` names the OCR and the finder in use."""
    done = tables.read("silver", "document_texts", ["document", "version", "deleted"])
    known = {(row["document"], row["version"]) for row in _rows(done)}
    found = [*_files(tables, sites, readers), *_mails(tables, own_domain, readers)]
    return [item for item in found if (item.document, item.version) not in known]


def _files(tables: Tables, sites: Sites, readers: str) -> Iterator[Unread]:
    for row in _rows(tables.read("silver", "files", ["key", "name", "site", "mime", "content", "deleted"])):
        if row["content"]:
            kind, title = sites.kind_of(row["site"]), row["name"]
            version = _version(readers, kind, title, row["content"])
            yield Unread(f"file/{row['key']}", version, title, kind, row["content"], row["mime"])


def _mails(tables: Tables, own_domain: str, readers: str) -> Iterator[Unread]:
    """A mail lies in several mailboxes and is read once."""
    columns = ["key", "message_id", "subject", "sender_email", "html", "deleted"]
    found: dict[str, dict[str, Any]] = {}
    for row in sorted(_rows(tables.read("silver", "mails", columns)), key=lambda row: row["key"]):
        found.setdefault(row["message_id"], row)
    for message_id, row in found.items():
        is_ours = row["sender_email"].rpartition("@")[2] == own_domain
        kind: Kind = "our mail" if is_ours else "their mail"
        title = row["subject"] or "(no subject)"
        yield Unread(f"mail/{message_id}", _version(readers, kind, title, row["html"]), title, kind, row["html"])


def _rows(table: Any) -> list[dict[str, Any]]:
    return [row for row in table.to_pylist() if not row["deleted"]] if table is not None else []


def _version(*parts: str) -> str:
    return hashlib.sha256("\0".join([str(METHOD), *parts]).encode()).hexdigest()[:16]
