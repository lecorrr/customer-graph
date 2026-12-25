"""Checks a query against the ontology and writes it anew with the reader's rights in it.

Every node and every edge gets the condition that the person may read it, also inside OPTIONAL
MATCH. So a query sees a graph that contains nothing else, and what it counts, compares or finds
missing is counted, compared or missing in that graph. The database gets this new text, never the
one that came in, and values only as parameters."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import TypeGuard

from customer_graph.core.cypher.parse import parse
from customer_graph.core.cypher.syntax import (
    Binary,
    Call,
    EdgePattern,
    Expression,
    Given,
    IsNull,
    Item,
    ListOf,
    Literal,
    Match,
    NodePattern,
    Path,
    Projection,
    Property,
    QueryRefused,
    Unary,
    Variable,
)
from customer_graph.core.ontology import NODES, ends_of

MOST_ROWS = 50
MOST_NODES = 12
AGGREGATES = frozenset({"count", "sum", "avg", "min", "max", "collect"})
# Name in Cypher, and how many arguments it takes at least and at most.
FUNCTIONS = {
    "count": ("count", 1, 1), "sum": ("sum", 1, 1), "avg": ("avg", 1, 1), "min": ("min", 1, 1), "max": ("max", 1, 1),
    "collect": ("collect", 1, 1), "size": ("size", 1, 1), "coalesce": ("coalesce", 1, 5), "round": ("round", 1, 1),
    "abs": ("abs", 1, 1), "tolower": ("toLower", 1, 1), "toupper": ("toUpper", 1, 1), "substring": ("substring", 2, 3),
}  # fmt: skip
# Amounts in different currencies must not be added up or compared.
MONEY = frozenset({"amount", "annual_fee"})
WITH_MONEY = frozenset({"sum", "avg", "min", "max"})
DATES = frozenset({"date", "datetime", "timestamp", "localdatetime", "duration"})


@dataclass(frozen=True, slots=True)
class GuardedQuery:
    """Runs with ``parameters`` plus ``me``, the ids of the person and of the person's groups."""

    text: str
    parameters: Mapping[str, object]
    # Headings of the columns, and for a column that holds the ids of nodes, their label.
    columns: tuple[str, ...]
    labels: tuple[str | None, ...]
    limit: int


def guard(text: str, given: Collection[str] = ()) -> GuardedQuery:
    """Our own queries may name values that are handed over later: ``given``. In a query from outside
    there are none, so a ``$`` in it is refused."""
    query = parse(text, given)
    writer = _Writer()
    parts = [writer.match(c) if isinstance(c, Match) else writer.projection(c) for c in query.clauses]
    last = query.clauses[-1]
    assert isinstance(last, Projection)
    return GuardedQuery(
        text="\n".join(parts),
        parameters=writer.parameters,
        columns=tuple(item.alias or item.text for item in last.items),
        labels=writer.labels,
        limit=_row_limit(last),
    )


def _row_limit(projection: Projection) -> int:
    return min(projection.limit if projection.limit is not None else MOST_ROWS, MOST_ROWS)


@dataclass(slots=True)
class _Writer:
    # A variable stands for a node of this label, for an edge (""), or for a value (None).
    scope: dict[str, str | None] = field(default_factory=dict)
    parameters: dict[str, object] = field(default_factory=dict)
    labels: tuple[str | None, ...] = ()
    nodes: int = 0
    hidden: int = 0

    # MATCH

    def match(self, clause: Match) -> str:
        filters: list[str] = []
        paths = ", ".join(self._path(path, filters) for path in clause.paths)
        if clause.where is not None:
            filters.append(f"({self._write(clause.where)})")
        keyword = "OPTIONAL MATCH" if clause.is_optional else "MATCH"
        return f"{keyword} {paths}" + (f" WHERE {' AND '.join(filters)}" if filters else "")

    def _path(self, path: Path, filters: list[str]) -> str:
        found = [self._node(node, filters) for node in path.nodes]
        text = found[0][0]
        for index, edge in enumerate(path.edges):
            text += self._edge(edge, found[index][1], found[index + 1][1], filters) + found[index + 1][0]
        return text

    def _node(self, node: NodePattern, filters: list[str]) -> tuple[str, str]:
        """The pattern and the label of the node."""
        self.nodes += 1
        if self.nodes > MOST_NODES:
            raise QueryRefused(f"the query names more than {MOST_NODES} nodes; ask in smaller steps")
        if node.variable in self.scope:
            return self._known_node(node, node.variable)
        if node.label is None:
            raise QueryRefused(f"give the node ({node.variable or ''}) a label, such as (c:Customer)")
        if node.label not in NODES:
            raise QueryRefused(f"there is no label {node.label}; the labels are {', '.join(NODES)}")
        name = self._declare(node.variable, node.label)
        filters.append(may_read(name))
        given = ", ".join(f"{self._checked(node.label, key)}: {self._write(value)}" for key, value in node.properties)
        return f"({name}:{node.label}" + (f" {{{given}}}" if given else "") + ")", node.label

    def _known_node(self, node: NodePattern, name: str) -> tuple[str, str]:
        label = self.scope[name]
        if not label:
            raise QueryRefused(f"{name} is not a node")
        if node.properties or node.label not in (None, label):
            raise QueryRefused(f"{name} is already a {label}; put further conditions into WHERE")
        return f"({name})", label

    def _edge(self, edge: EdgePattern, left: str, right: str, filters: list[str]) -> str:
        if not edge.types:
            raise QueryRefused(f"say which type of edge connects {left} and {right}")
        direction = {self._direction(kind, edge.direction, left, right) for kind in edge.types}
        if len(direction) > 1:
            raise QueryRefused(f"{' and '.join(edge.types)} point in different directions; match them separately")
        if edge.variable in self.scope:
            raise QueryRefused(f"{edge.variable} is used twice")
        name = self._declare(edge.variable, "")
        filters.append(may_read(name))
        body = f"[{name}:{'|'.join(edge.types)}]"
        return f"-{body}->" if direction == {"->"} else f"<-{body}-"

    @staticmethod
    def _direction(kind: str, written: str, left: str, right: str) -> str:
        ends = ends_of(kind)
        if not ends:
            raise QueryRefused(f"there is no edge type {kind}")
        fits = [arrow for arrow, pair in (("->", (left, right)), ("<-", (right, left))) if pair in ends]
        if written in fits:
            return written
        if written == "-" and len(fits) == 1:
            return fits[0]
        if written == "-" and fits:
            raise QueryRefused(f"say in which direction {kind} points")
        shown = " or ".join(f"(:{start})-[:{kind}]->(:{end})" for start, end in ends)
        raise QueryRefused(f"{kind} does not connect {left} and {right} like that; it is {shown}")

    def _declare(self, variable: str | None, label: str) -> str:
        if variable is None:
            self.hidden += 1
            return f"_{self.hidden}"
        if variable.startswith("_"):
            raise QueryRefused(f"a variable cannot start with an underscore: {variable}")
        self.scope[variable] = label
        return variable

    # WITH and RETURN

    def projection(self, clause: Projection) -> str:
        """What follows a WITH sees only what it passes on."""
        is_last = clause.keyword == "RETURN"
        _check_money(clause)
        written, after, labels = [], dict[str, str | None](), []
        for index, item in enumerate(clause.items):
            name, meaning = self._name_of(item, index, is_last=is_last)
            if name in after:
                raise QueryRefused(f"two columns are called {name}")
            text = item.expression.name if isinstance(item.expression, Variable) else ""
            written.append(f"{text or self._write(item.expression, in_projection=True)} AS {name}")
            after[name] = meaning
            labels.append(self._label_of_ids(item.expression))
        before = self.scope
        self.scope = before | after
        order = [f"{self._write(key, in_projection=True)}{' DESC' if down else ''}" for key, down in clause.order]
        self.scope = after
        text = f"{clause.keyword} {'DISTINCT ' if clause.is_distinct else ''}{', '.join(written)}"
        text += f" ORDER BY {', '.join(order)}" if order else ""
        text += f" SKIP {clause.skip}" if clause.skip is not None else ""
        if is_last:
            self.labels = tuple(labels)
            # One more than wanted tells whether something was cut off.
            return f"{text} LIMIT {_row_limit(clause) + 1}"
        text += f" LIMIT {clause.limit}" if clause.limit is not None else ""
        return f"{text} WHERE {self._write(clause.where)}" if clause.where is not None else text

    def _name_of(self, item: Item, index: int, *, is_last: bool) -> tuple[str, str | None]:
        """What the item is called from here on, and what it stands for."""
        if item.alias is not None and item.alias.startswith("_"):
            raise QueryRefused(f"a name cannot start with an underscore: {item.alias}")
        if isinstance(item.expression, Variable):
            meaning = self._meaning(item.expression.name)
            if meaning is not None and is_last:
                raise QueryRefused(f"return properties such as {item.expression.name}.id, not the whole node or edge")
            return item.alias or item.expression.name, meaning
        if item.alias is None and not is_last:
            raise QueryRefused(f"give {item.text} a name: {item.text} AS …")
        return item.alias or f"_column{index}", None

    def _label_of_ids(self, expression: Expression) -> str | None:
        if isinstance(expression, Property) and expression.name == "id":
            return self.scope.get(expression.variable) or None
        return None

    # Expressions

    def _meaning(self, name: str) -> str | None:
        if name not in self.scope:
            known = ", ".join(sorted(self.scope)) or "none"
            raise QueryRefused(f"there is no variable {name} here; known are: {known}")
        return self.scope[name]

    @staticmethod
    def _checked(label: str, name: str) -> str:
        if name not in NODES[label].properties:
            raise QueryRefused(f"{label} has no property {name}; it has {', '.join(NODES[label].properties)}")
        return name

    def _write(self, expression: Expression, *, in_projection: bool = False) -> str:
        def write(part: Expression) -> str:
            return self._write(part, in_projection=in_projection)

        match expression:
            case Literal() | Given():
                text = self._bound(expression)
            case Variable(name=name):
                text = self._value(name)
            case Property(variable=variable, name=name):
                text = self._property(variable, name)
            case ListOf(items=items):
                text = f"[{', '.join(write(item) for item in items)}]"
            case Unary(operator=operator, operand=operand):
                text = f"({operator} {write(operand)})"
            case Binary(operator=operator, left=left, right=right):
                text = f"({write(left)} {operator} {write(right)})"
            case IsNull(operand=operand, is_negated=is_negated):
                text = f"({self._as_whole(operand) or write(operand)} IS {'NOT ' if is_negated else ''}NULL)"
            case Call():
                text = self._call(expression, in_projection=in_projection)
        return text

    def _bound(self, value: Literal | Given) -> str:
        if isinstance(value, Given):
            return f"${value.name}"
        if value.value is None:
            return "null"
        name = f"p{len(self.parameters)}"
        self.parameters[name] = value.value
        return f"${name}"

    def _value(self, name: str) -> str:
        if self._meaning(name) is not None:
            raise QueryRefused(f"{name} is a node or an edge; use one of its properties, such as {name}.id")
        return name

    def _property(self, variable: str, name: str) -> str:
        label = self._meaning(variable)
        if not label:
            raise QueryRefused(f"{variable} has no properties")
        return f"{variable}.{self._checked(label, name)}"

    def _as_whole(self, expression: Expression) -> str | None:
        """A node by itself, where only its presence matters."""
        if isinstance(expression, Variable) and self._meaning(expression.name) is not None:
            return expression.name
        return None

    def _call(self, call: Call, *, in_projection: bool) -> str:
        if call.function in DATES:
            raise QueryRefused("days are texts such as '2026-12-31', moments such as '2026-12-31T09:30:00Z'")
        if call.function not in FUNCTIONS:
            raise QueryRefused(f"there is no function {call.function}; there are {', '.join(FUNCTIONS)}")
        name, fewest, most = FUNCTIONS[call.function]
        if call.function in AGGREGATES and not in_projection:
            raise QueryRefused(f"{name}() belongs into WITH or RETURN; name the result there and compare it after WITH")
        if call.is_star:
            if name != "count":
                raise QueryRefused(f"{name}(*) does not exist")
            return "count(*)"
        if not fewest <= len(call.arguments) <= most:
            raise QueryRefused(f"{name}() takes {fewest if fewest == most else f'{fewest} to {most}'} arguments")
        whole = self._as_whole(call.arguments[0]) if name == "count" else None
        # An aggregate inside another one has no meaning, so what is inside is no projection.
        inner = in_projection and call.function not in AGGREGATES
        written = whole or ", ".join(self._write(a, in_projection=inner) for a in call.arguments)
        return f"{name}({'DISTINCT ' if call.is_distinct else ''}{written})"


def _check_money(clause: Projection) -> None:
    beside = {item.expression.variable for item in clause.items if _is_property(item.expression, {"currency"})}
    for item in clause.items:
        call = item.expression
        if isinstance(call, Call) and call.function in WITH_MONEY:
            for argument in call.arguments:
                if _is_property(argument, MONEY) and argument.variable not in beside:
                    raise QueryRefused(
                        f"amounts come in several currencies: put {argument.variable}.currency beside {item.text}"
                    )


def _is_property(expression: Expression, names: Collection[str]) -> TypeGuard[Property]:
    return isinstance(expression, Property) and expression.name in names


def may_read(name: str) -> str:
    """The condition for a node or an edge. ``$me`` holds the ids of the person and their groups."""
    return f"any(reader IN {name}.readers WHERE reader IN $me)"
