"""An answer is a list of claims, each with the evidence it rests on."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Citation(Part):
    evidence: str = Field(description="Evidence id from a tool result, such as E12.")
    quote: str | None = Field(
        description="For a passage: the words that support the claim, copied exactly. For a row or a calculation: null."
    )


class Claim(Part):
    text: str = Field(description="One statement in plain English, one or two sentences.")
    citations: list[Citation] = Field(description="At least one.")


class Draft(Part):
    """What the model has to answer with."""

    claims: list[Claim] = Field(description="The answer in the order it should be read. Empty if nothing was found.")
    not_found: str | None = Field(
        description="What was asked and could not be found, in one sentence without any facts. Otherwise null."
    )


class SourceLink(Part):
    label: str
    id: str
    title: str
    url: str | None


class ShownEvidence(Part):
    """Something a claim rests on: a row of the graph, a passage of a document, or a calculation."""

    id: str
    text: str
    # For a row: its values, and the query that gave it.
    row: dict[str, Any] | None = None
    query: str | None = None
    # For a passage: where it stands.
    title: str | None = None
    page: int | None = None
    # When the document was written.
    date: str | None = None
    sources: list[SourceLink]


class Answer(Part):
    """What the person gets. Every claim in it has passed the checks."""

    claims: list[Claim]
    not_found: str | None
    evidence: list[ShownEvidence]
    # How many claims the checks refused and the model could not correct.
    dropped: int = 0
