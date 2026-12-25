"""The parts a query is made of, once it has been read."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Literal:
    value: str | int | float | bool | None


@dataclass(frozen=True, slots=True)
class Given:
    """A value that is handed over when the query runs. The query says ``$name``."""

    name: str


@dataclass(frozen=True, slots=True)
class ListOf:
    items: tuple["Expression", ...]


@dataclass(frozen=True, slots=True)
class Variable:
    name: str


@dataclass(frozen=True, slots=True)
class Property:
    variable: str
    name: str


@dataclass(frozen=True, slots=True)
class Call:
    function: str
    arguments: tuple["Expression", ...]
    is_distinct: bool = False
    # count(*)
    is_star: bool = False


@dataclass(frozen=True, slots=True)
class Unary:
    operator: str
    operand: "Expression"


@dataclass(frozen=True, slots=True)
class Binary:
    operator: str
    left: "Expression"
    right: "Expression"


@dataclass(frozen=True, slots=True)
class IsNull:
    operand: "Expression"
    is_negated: bool


Expression = Literal | Given | ListOf | Variable | Property | Call | Unary | Binary | IsNull


@dataclass(frozen=True, slots=True)
class NodePattern:
    variable: str | None
    label: str | None
    properties: tuple[tuple[str, Expression], ...] = ()


@dataclass(frozen=True, slots=True)
class EdgePattern:
    variable: str | None
    types: tuple[str, ...]
    # "->", "<-", or "-" if the writer did not say
    direction: str


@dataclass(frozen=True, slots=True)
class Path:
    """``edges[i]`` connects ``nodes[i]`` with ``nodes[i + 1]``."""

    nodes: tuple[NodePattern, ...]
    edges: tuple[EdgePattern, ...]


@dataclass(frozen=True, slots=True)
class Match:
    is_optional: bool
    paths: tuple[Path, ...]
    where: Expression | None


@dataclass(frozen=True, slots=True)
class Item:
    expression: Expression
    alias: str | None
    # As it was written, for the heading of the column.
    text: str


@dataclass(frozen=True, slots=True)
class Projection:
    """``WITH`` or ``RETURN``."""

    keyword: str
    is_distinct: bool
    items: tuple[Item, ...]
    # Expression and whether it sorts downwards.
    order: tuple[tuple[Expression, bool], ...]
    skip: int | None
    limit: int | None
    where: Expression | None = None


@dataclass(frozen=True, slots=True)
class Query:
    clauses: tuple[Match | Projection, ...]


class QueryRefused(Exception):
    """The query is not one the guard lets through. The message tells the writer what to change."""
