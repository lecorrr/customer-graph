"""What goes in and out of the API."""

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from customer_graph.assistant import Answer

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EarlierTurn(Shape):
    question: Text
    answer: Annotated[str, StringConstraints(max_length=8000)]


class Question(Shape):
    question: Text
    # The page sends the conversation along. Whoever changes it can only mislead themselves.
    earlier: list[EarlierTurn] = Field(default=[], max_length=3)


class StepEvent(Shape):
    tool: str
    text: str


class AnswerEvent(Shape):
    answer: Answer
    seconds: float
    usd: float


class ErrorEvent(Shape):
    message: str


class SignInAddresses(Shape):
    authorization_endpoint: str
    token_endpoint: str
    client_id: str
    scope: str


class Status(Shape):
    graph: str
    as_of: str
    # When each system was last read.
    last_batches: dict[str, str]
    can_answer: bool


class CustomerLine(Shape):
    id: str
    name: str
    country: str | None
    tier: int | None
    risk_points: int
    renewal: str | None
    last_notice_day: str | None


class Section(Shape):
    name: str
    columns: list[str]
    # For a column with the ids of records, what kind they are.
    labels: list[str | None]
    rows: list[list[Any]]
    is_cut_off: bool


class Brief(Shape):
    sections: list[Section]
    # "Contract/LM-2025-1103" and where to open it.
    links: dict[str, str]


class Node(Shape):
    id: str
    label: str
    title: str


class Edge(Shape):
    source: str
    target: str
    kind: str


class Picture(Shape):
    nodes: list[Node]
    edges: list[Edge]


class Passage(Shape):
    document: str
    title: str
    text: str
    page: int | None
    date: str | None
    url: str | None
