"""Before anything is paid, two stand-ins for the model go through the whole runner. One knows the
right query for every question: it has to pass everywhere, or a question, a check of the assistant
or the grading is wrong. The other one finds nothing, and shows how much that alone would pass."""

import json
import re
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
from anthropic import AsyncAnthropic

from customer_graph.assistant import Assistant, Links
from customer_graph.graph import Graphs
from customer_graph.models import ASSISTANT_MODEL
from evals.ask import Run, Setup, ask_all
from evals.facts import Fact
from evals.questions import Question
from evals.references import line

type Body = dict[str, Any]
type Model = Callable[[Body], Body]

NOTHING = "Nothing like that was found."


async def rehearse(graphs: Graphs, asked: Sequence[Question], model: Model, name: str, file: Path) -> Run:
    broken: list[Exception] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        try:
            return _answered(request, model)
        except Exception as e:
            broken.append(e)  # the client takes it for a lost connection
            raise

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    async with AsyncAnthropic(api_key="none", base_url="https://nobody.invalid", http_client=http) as client:
        assistant = Assistant(client, ASSISTANT_MODEL, Links(None, None, None))
        version = graphs.for_person([]).version
        setup = Setup(
            model=name, effort="none", prompt=assistant.prompt_version, graph=version.publication,
            embedder=version.embedder,
        )  # fmt: skip
        run = Run.at(file, setup)
        await ask_all(run, assistant, graphs, asked, rounds=1, usd=Decimal(1), at_once=4)
    if broken:
        raise broken[0]
    return run


def finds_nothing(_: Body) -> Body:
    return _says({}, NOTHING)


def knows(asked: Iterable[Question]) -> Model:
    known = {(question.asker.name, question.text): question for question in asked}

    def play(body: Body) -> Body:
        messages = body["messages"]
        who, text = _who_asks_what(messages[0]["content"])
        question = known[who, text]
        if question.reference is None or question.nothing:
            return _says({}, NOTHING)
        if len(messages) == 1:
            return _uses("query_graph", cypher=question.reference)
        found = json.loads(messages[-1]["content"][0]["content"])
        facts = question.expected or question.one_of[0]
        if len(messages) == 3 and not any(fact.is_in(line(row)) for fact in facts for row in found["rows"].values()):
            # The row is about a document, and the answer stands in its text.
            return _uses("read_document", document_id=next(iter(found["rows"].values()))["d.id"], start=0)
        limit = ", as far as you can see" if question.partial else ""
        return _says({f"The source says {fact.spellings[0]}{limit}.": _support(fact, found) for fact in facts}, None)

    return play


def _support(fact: Fact, found: Body) -> list[Body]:
    """The first row that holds the fact, or the sentence of a passage."""
    for key, row in found.get("rows", {}).items():
        if fact.is_in(line(row)):
            return [{"evidence": key, "quote": None}]
    for passage in found.get("passages", []):
        for sentence in re.split(r"(?<=[.!?])\s+", passage["text"]):
            if fact.is_in(sentence):
                return [{"evidence": passage["evidence"], "quote": sentence}]
    return []


def _who_asks_what(content: Any) -> tuple[str, str]:
    text = content if isinstance(content, str) else content[0]["text"]
    found = re.search(r"The person who asks is ([^,.]+).*?\n\nQuestion: (.*)", text, re.DOTALL)
    if found is None:
        raise ValueError(f"the first message has another shape now: {text[:200]!r}")
    return found[1], found[2]


def _uses(tool: str, **given: Any) -> Body:
    return {
        "content": [{"type": "tool_use", "id": "toolu_1", "name": tool, "input": given}], "stop_reason": "tool_use",
    }  # fmt: skip


def _says(claims: dict[str, list[Body]], not_found: str | None) -> Body:
    draft = {"claims": [{"text": t, "citations": cited} for t, cited in claims.items()], "not_found": not_found}
    return {"content": [{"type": "text", "text": json.dumps(draft)}], "stop_reason": "end_turn"}


def _answered(request: httpx2.Request, model: Model) -> httpx2.Response:
    body = json.loads(request.content)
    message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "stop_sequence": None}
    return httpx2.Response(200, json={**message, **model(body), "usage": {"input_tokens": 0, "output_tokens": 0}})
