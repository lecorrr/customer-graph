"""What a finder says it saw in a document. Nothing here counts until ``checks`` has compared it with
the text. The descriptions are part of the schema the model has to fill in."""

from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from customer_graph.documents import Passage

TermName = Literal[
    "contract", "party", "amendment", "signed_on", "starts_on", "ends_on", "notice_days", "renewal_months",
    "uplift_cap_pct", "p1_response_hours", "annual_fee", "currency", "products",
]  # fmt: skip
ConcernKind = Literal["lost trust", "other supplier", "renewal in doubt"]
# Decides what is looked for: only our own people make promises, only the customer has concerns.
Kind = Literal["contract", "notes", "our mail", "their mail", "other"]


class _Seen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    passage: int = Field(description="Number of the passage that says so")
    quote: str = Field(description="The words that say so, copied exactly from that passage")


class SeenTerm(_Seen):
    name: TermName
    value: str = Field(description="Days as YYYY-MM-DD, numbers as plain digits, products separated by semicolons")


class SeenPromise(_Seen):
    feature: str = Field(description="What was promised, in the words of the text, without the date")
    due_on: date = Field(description="The day by which it was promised")
    issue_key: str | None = Field(description="Key of the work item if the text names one, such as POL-1042")


class SeenConcern(_Seen):
    kind: ConcernKind


@dataclass(frozen=True, slots=True)
class Reading:
    """A document as a finder gets it."""

    document: str
    title: str
    kind: Kind
    passages: tuple[Passage, ...]


class Finder(Protocol):
    @property
    def name(self) -> str:
        """Kept with every finding. A new name means that all documents are read again."""

    def terms(self, reading: Reading) -> list[SeenTerm]: ...

    def promises(self, reading: Reading) -> list[SeenPromise]: ...

    def concerns(self, reading: Reading) -> list[SeenConcern]: ...


class FinderFailed(Exception):
    """The finder gave no usable answer for this document."""
