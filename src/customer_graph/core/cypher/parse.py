"""Reads the part of Cypher the assistant may use: MATCH, OPTIONAL MATCH, WHERE, WITH and RETURN.

The parser knows nothing else, so a query that writes, calls a procedure or loads a file has no form
in which it could get through."""

import re
from collections.abc import Collection
from dataclasses import dataclass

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
    Query,
    QueryRefused,
    Unary,
    Variable,
)

LONGEST_QUERY = 4000
DEEPEST_NESTING = 25
TOKENS = re.compile(
    r"""(?P<space>\s+)
      | (?P<string>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")
      | (?P<number>\d+\.\d+|\d+)
      | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
      | (?P<given>\$[a-z_]+)
      | (?P<symbol><=|>=|<>|->|<-|[()\[\]{}:,.|=<>+\-*/%])""",
    re.VERBOSE | re.DOTALL,
)
ESCAPES = {"\\": "\\", "'": "'", '"': '"', "n": "\n", "t": "\t"}
WORDS = frozenset(
    {"MATCH", "OPTIONAL", "WHERE", "WITH", "RETURN", "DISTINCT", "ORDER", "BY", "SKIP", "LIMIT", "AS", "ASC", "DESC"}
    | {"ASCENDING", "DESCENDING", "AND", "OR", "NOT", "IN", "CONTAINS", "STARTS", "ENDS", "IS", "NULL", "TRUE", "FALSE"}
)
ABSENT = {
    "UNION": "ask two questions instead",
    "UNWIND": "use IN with a list",
    "CASE": "return the properties and decide yourself",
    "EXISTS": "use OPTIONAL MATCH and keep the rows where the other node IS NULL or IS NOT NULL",
    "XOR": "use AND, OR and NOT",
    "CALL": "procedures cannot be called",
} | dict.fromkeys(
    ("CREATE", "MERGE", "SET", "DELETE", "DETACH", "REMOVE", "DROP", "FOREACH", "LOAD"), "the graph can only be read"
)


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    start: int
    end: int

    @property
    def word(self) -> str:
        return self.text.upper() if self.kind == "name" else ""


def parse(text: str, given: Collection[str] = ()) -> Query:
    """``given`` are the names that may stand in the text as ``$name``."""
    return _Parser(text, given).query()


def _tokens(text: str, given: Collection[str]) -> list[Token]:
    if len(text) > LONGEST_QUERY:
        raise QueryRefused(f"the query is longer than {LONGEST_QUERY} characters")
    tokens, place = [], 0
    while place < len(text):
        match = TOKENS.match(text, place)
        if match is None or (match["given"] and match["given"][1:] not in given):
            hint = "; write values into the query itself" if text[place] == "$" else ""
            raise QueryRefused(f"unexpected character {text[place]!r} at position {place}{hint}")
        kind = match.lastgroup or ""
        if kind != "space":
            tokens.append(Token(kind, match[0], place, match.end()))
        place = match.end()
    return [*tokens, Token("end", "the end", place, place)]


class _Parser:
    def __init__(self, text: str, given: Collection[str]) -> None:
        self._text = text
        self._tokens = _tokens(text, given)
        self._at = 0
        self._depth = 0

    # Clauses

    def query(self) -> Query:
        clauses: list[Match | Projection] = []
        while True:
            if self._take_word("OPTIONAL"):
                self._need_word("MATCH")
                clauses.append(self._match(is_optional=True))
            elif self._take_word("MATCH"):
                clauses.append(self._match(is_optional=False))
            elif self._take_word("WITH"):
                clauses.append(self._projection("WITH"))
            elif self._take_word("RETURN"):
                clauses.append(self._projection("RETURN"))
                break
            else:
                raise self._unexpected("MATCH, OPTIONAL MATCH, WITH or RETURN")
        if self._now.kind != "end":
            raise self._unexpected("nothing after RETURN … LIMIT")
        if not isinstance(clauses[0], Match):
            raise QueryRefused("a query starts with MATCH")
        return Query(tuple(clauses))

    def _match(self, *, is_optional: bool) -> Match:
        paths = [self._path()]
        while self._take(","):
            paths.append(self._path())
        return Match(is_optional, tuple(paths), self._expression() if self._take_word("WHERE") else None)

    def _projection(self, keyword: str) -> Projection:
        is_distinct = self._take_word("DISTINCT")
        items = [self._item()]
        while self._take(","):
            items.append(self._item())
        order: list[tuple[Expression, bool]] = []
        if self._take_word("ORDER"):
            self._need_word("BY")
            order.append(self._sort())
            while self._take(","):
                order.append(self._sort())
        skip = self._whole() if self._take_word("SKIP") else None
        limit = self._whole() if self._take_word("LIMIT") else None
        where = self._expression() if keyword == "WITH" and self._take_word("WHERE") else None
        return Projection(keyword, is_distinct, tuple(items), tuple(order), skip, limit, where)

    def _item(self) -> Item:
        start = self._now.start
        expression = self._expression()
        text = self._text[start : self._tokens[self._at - 1].end]
        return Item(expression, self._name("a name") if self._take_word("AS") else None, text)

    def _sort(self) -> tuple[Expression, bool]:
        expression = self._expression()
        if self._take_word("DESC") or self._take_word("DESCENDING"):
            return expression, True
        if not self._take_word("ASC"):
            self._take_word("ASCENDING")
        return expression, False

    # Patterns

    def _path(self) -> Path:
        nodes, edges = [self._node()], []
        while self._now.text in ("-", "<-"):
            edges.append(self._edge())
            nodes.append(self._node())
        return Path(tuple(nodes), tuple(edges))

    def _node(self) -> NodePattern:
        self._need("(")
        variable = self._name("a variable") if self._now.kind == "name" else None
        label = self._name("a label") if self._take(":") else None
        properties: list[tuple[str, Expression]] = []
        if self._take("{"):
            while True:
                name = self._name("a property")
                self._need(":")
                properties.append((name, self._expression()))
                if not self._take(","):
                    break
            self._need("}")
        self._need(")")
        return NodePattern(variable, label, tuple(properties))

    def _edge(self) -> EdgePattern:
        is_left = self._take("<-")
        if not is_left:
            self._need("-")
        if not self._take("["):
            raise QueryRefused("say which type of edge connects two nodes, such as (k:Contract)-[:COVERS]->(p:Product)")
        variable = self._name("a variable") if self._now.kind == "name" else None
        types = []
        if self._take(":"):
            types.append(self._name("a type"))
            while self._take("|"):
                self._take(":")
                types.append(self._name("a type"))
        if self._now.text == "*":
            raise QueryRefused("paths of variable length are not available; write every step")
        self._need("]")
        is_right = self._take("->")
        if not is_right:
            self._need("-")
        if is_left and is_right:
            raise QueryRefused("an edge points in one direction")
        return EdgePattern(variable, tuple(types), "<-" if is_left else "->" if is_right else "-")

    # Expressions, from the weakest binding to the strongest

    def _expression(self) -> Expression:
        self._depth += 1
        if self._depth > DEEPEST_NESTING:
            raise QueryRefused("the conditions are nested too deeply")
        try:
            left = self._all_of()
            while self._take_word("OR"):
                left = Binary("OR", left, self._all_of())
            return left
        finally:
            self._depth -= 1

    def _all_of(self) -> Expression:
        left = self._negation()
        while self._take_word("AND"):
            left = Binary("AND", left, self._negation())
        return left

    def _negation(self) -> Expression:
        negations = 0
        while self._take_word("NOT"):
            negations += 1
        comparison = self._comparison()
        return Unary("NOT", comparison) if negations % 2 else comparison

    def _comparison(self) -> Expression:
        left = self._sum()
        if self._take_word("IS"):
            is_negated = self._take_word("NOT")
            self._need_word("NULL")
            return IsNull(left, is_negated)
        operator = self._comparison_operator()
        return Binary(operator, left, self._sum()) if operator else left

    def _comparison_operator(self) -> str | None:
        for symbol in ("=", "<>", "<=", ">=", "<", ">"):
            if self._take(symbol):
                return symbol
        for word in ("IN", "CONTAINS"):
            if self._take_word(word):
                return word
        for word in ("STARTS", "ENDS"):
            if self._take_word(word):
                self._need_word("WITH")
                return f"{word} WITH"
        return None

    def _sum(self) -> Expression:
        left = self._product()
        while self._now.text in ("+", "-") and self._now.kind == "symbol":
            left = Binary(self._next().text, left, self._product())
        return left

    def _product(self) -> Expression:
        left = self._signed()
        while self._now.text in ("*", "/", "%") and self._now.kind == "symbol":
            left = Binary(self._next().text, left, self._signed())
        return left

    def _signed(self) -> Expression:
        if self._take("-"):
            return Unary("-", self._primary())
        return self._primary()

    def _primary(self) -> Expression:
        token = self._now
        if token.kind == "string":
            return Literal(_unquoted(self._next().text))
        if token.kind == "number":
            text = self._next().text
            return Literal(float(text) if "." in text else int(text))
        if token.word in ("TRUE", "FALSE", "NULL"):
            self._next()
            return Literal({"TRUE": True, "FALSE": False, "NULL": None}[token.word])
        if self._take("("):
            inner = self._expression()
            is_pattern = self._now.text == ":"
            if not is_pattern:
                self._need(")")
                is_pattern = self._now.text == "<-" or (self._now.text == "-" and self._after.text == "[")
            if is_pattern:
                raise QueryRefused(
                    "a pattern cannot be a condition; use OPTIONAL MATCH and keep the rows where the other node "
                    "IS NULL or IS NOT NULL"
                )
            return inner
        if self._take("["):
            return self._list()
        return self._named()

    def _list(self) -> ListOf:
        items: list[Expression] = []
        if not self._take("]"):
            items.append(self._expression())
            while self._take(","):
                items.append(self._expression())
            self._need("]")
        return ListOf(tuple(items))

    def _named(self) -> Expression:
        if self._now.kind == "given":
            return Given(self._next().text[1:])
        name = self._name("a value")
        if self._take("."):
            return Property(name, self._name("a property"))
        if not self._take("("):
            return Variable(name)
        if self._take("*"):
            self._need(")")
            return Call(name.lower(), (), is_star=True)
        is_distinct = self._take_word("DISTINCT")
        arguments: list[Expression] = []
        if not self._take(")"):
            arguments.append(self._expression())
            while self._take(","):
                arguments.append(self._expression())
            self._need(")")
        return Call(name.lower(), tuple(arguments), is_distinct)

    # Tokens

    @property
    def _now(self) -> Token:
        return self._tokens[self._at]

    @property
    def _after(self) -> Token:
        return self._tokens[min(self._at + 1, len(self._tokens) - 1)]

    def _next(self) -> Token:
        token = self._now
        self._at += 1
        return token

    def _take(self, symbol: str) -> bool:
        if self._now.kind == "symbol" and self._now.text == symbol:
            self._at += 1
            return True
        return False

    def _take_word(self, word: str) -> bool:
        if self._now.word == word:
            self._at += 1
            return True
        return False

    def _need(self, symbol: str) -> None:
        if not self._take(symbol):
            raise self._unexpected(repr(symbol))

    def _need_word(self, word: str) -> None:
        if not self._take_word(word):
            raise self._unexpected(word)

    def _name(self, what: str) -> str:
        if self._now.kind != "name" or self._now.word in WORDS:
            raise self._unexpected(what)
        return self._next().text

    def _whole(self) -> int:
        if self._now.kind != "number" or "." in self._now.text:
            raise self._unexpected("a whole number")
        return int(self._next().text)

    def _unexpected(self, wanted: str) -> QueryRefused:
        token = self._now
        if token.word in ABSENT:
            return QueryRefused(f"{token.word} is not available here: {ABSENT[token.word]}")
        place = "at the end" if token.kind == "end" else f"at position {token.start}, before {token.text!r}"
        return QueryRefused(f"expected {wanted} {place}")


def _unquoted(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if match[1] not in ESCAPES:
            raise QueryRefused(f"unknown escape \\{match[1]} in a text")
        return ESCAPES[match[1]]

    return re.sub(r"\\(.)", replace, text[1:-1], flags=re.DOTALL)
