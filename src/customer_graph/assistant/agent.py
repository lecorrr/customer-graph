"""One question from beginning to end: the model looks things up and answers in claims, code checks them."""

import asyncio
import hashlib
import logging
import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from importlib import resources
from typing import Any, Literal

from anthropic import APIError, AsyncAnthropic, AsyncAnthropicFoundry, transform_schema
from anthropic.types import Message, MessageParam, TextBlockParam, ToolParam, ToolResultBlockParam, ToolUseBlock
from opentelemetry import trace
from opentelemetry.trace import Span, StatusCode, set_span_in_context
from pydantic import ValidationError

from customer_graph.assistant.answer import Answer, Claim, Draft
from customer_graph.assistant.checks import ClaimChecker, Refused
from customer_graph.assistant.evidence import EvidenceLog
from customer_graph.assistant.sources import Links, shown_evidence
from customer_graph.assistant.tools import TOOLS, Toolbox, ToolFailed
from customer_graph.core.ontology import as_text
from customer_graph.graph import PersonalGraph
from customer_graph.models import Spend

log = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

Effort = Literal["low", "medium", "high", "xhigh", "max"]
OUT_OF_ROUNDS = "You have used all rounds. Answer now with the evidence you have, without further calls."
TURNS_REMEMBERED = 3


@dataclass(frozen=True, slots=True)
class Limits:
    """What one question may use up."""

    rounds: int = 12
    seconds: float = 150.0
    usd: Decimal = Decimal("0.50")
    # For one reply, its thinking included. What is not used costs nothing.
    output_tokens: int = 16_000


@dataclass(frozen=True, slots=True)
class Asker:
    name: str
    title: str | None = None


@dataclass(frozen=True, slots=True)
class Turn:
    """An earlier question of the same conversation and what was answered."""

    question: str
    answer: str


@dataclass(frozen=True, slots=True)
class Step:
    """Something the assistant is doing, for whoever waits."""

    tool: str
    text: str


@dataclass(frozen=True, slots=True)
class Answered:
    answer: Answer
    spend: Spend
    seconds: float
    rounds: int
    # What was refused in the first draft and why, for the evaluations.
    refused: tuple[Refused, ...] = ()


class AssistantFailed(Exception):
    """There is no answer. The message is for the person who asked."""

    # A question without an answer has been paid for as well.
    spend: Spend | None = None


@dataclass(slots=True)
class _Run:
    """The state of one question. Messages are only ever added, because the model's thinking is
    valid only behind exactly what it was written after."""

    toolbox: Toolbox
    evidence: EvidenceLog
    messages: list[MessageParam]
    span: Span
    started: float = field(default_factory=time.monotonic)
    spend: Spend = field(default_factory=Spend)
    rounds: int = 0


class Assistant:
    def __init__(
        self,
        client: AsyncAnthropic | AsyncAnthropicFoundry,
        model: str,
        links: Links,
        limits: Limits | None = None,
        effort: Effort = "medium",
    ) -> None:
        self._client = client
        self._model = model
        self._links = links
        self._limits = limits or Limits()
        self._effort = effort
        self._instructions = f"{_prompt('assistant.md')}{graph_guide()}"
        self.prompt_version = hashlib.sha256(self._instructions.encode()).hexdigest()[:8]

    async def answer(
        self, question: str, graph: PersonalGraph, asker: Asker, earlier: Sequence[Turn] = ()
    ) -> AsyncIterator[Step | Answered]:
        """What is being done, step by step, and at the end the answer."""
        # Not the current span: between two steps the caller runs, and may close this in another context.
        about = {"model": self._model, "prompt": self.prompt_version, "graph": graph.version.graph}
        span = tracer.start_span("answer", attributes=about)
        evidence = EvidenceLog()
        first = _first_message(question, graph, asker, earlier)
        run = _Run(Toolbox(graph, evidence), evidence, [{"role": "user", "content": first}], span)
        try:
            async for step in self._answer(run, graph, question):
                yield step
        except AssistantFailed as failure:
            failure.spend = run.spend
            span.set_status(StatusCode.ERROR, str(failure))
            raise
        finally:
            span.end()

    async def _answer(self, run: _Run, graph: PersonalGraph, question: str) -> AsyncIterator[Step | Answered]:
        today = graph.version.as_of.date()
        async for step in self._look_things_up(run):
            yield step
        draft = _read_draft(run.messages)
        passed, refused = await self._check(run, draft, question, today)
        final, dropped = draft, 0
        if refused:
            yield Step("check", f"Correcting {len(refused)} of {len(draft.claims)} claims")
            run.messages.append({"role": "user", "content": _what_to_correct(refused)})
            async for step in self._look_things_up(run):
                yield step
            final = _read_draft(run.messages)
            passed, still_refused = await self._check(run, final, question, today)
            dropped = len(still_refused)
        run.span.set_attributes({"claims": len(passed), "claims.refused": len(refused), "claims.dropped": dropped})
        yield Answered(
            answer=await self._final(run, graph, passed, final.not_found, dropped),
            spend=run.spend,
            seconds=time.monotonic() - run.started,
            rounds=run.rounds,
            refused=tuple(refused),
        )

    async def _look_things_up(self, run: _Run) -> AsyncIterator[Step]:
        """Calls the model and its tools until it answers. The answer is then the last message."""
        while True:
            response = await self._call(run)
            run.messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "end_turn":
                return
            if response.stop_reason != "tool_use":
                raise AssistantFailed(_reason(response.stop_reason))
            calls = [block for block in response.content if isinstance(block, ToolUseBlock)]
            results: list[ToolResultBlockParam | TextBlockParam] = []
            for call in calls:
                yield Step(call.name, _describe(call.name, call.input))
                results.append(await _use(run, call, may_look=run.rounds < self._limits.rounds))
            if run.rounds == self._limits.rounds - 1:
                results.append({"type": "text", "text": OUT_OF_ROUNDS})
            run.messages.append({"role": "user", "content": results})

    async def _call(self, run: _Run) -> Message:
        limits = self._limits
        left = limits.seconds - (time.monotonic() - run.started)
        if left <= 0:
            raise AssistantFailed("The answer took too long. Please ask a narrower question.")
        if run.spend.usd >= limits.usd:
            raise AssistantFailed("The question needed more work than one question may use. Please ask a narrower one.")
        if run.rounds >= limits.rounds + 2:
            raise AssistantFailed("No answer was found within the allowed number of steps.")
        run.rounds += 1
        with tracer.start_as_current_span("model", set_span_in_context(run.span)) as span:
            try:
                response = await asyncio.wait_for(self._request(run.messages), left)
            except TimeoutError as e:
                raise AssistantFailed("The answer took too long. Please ask a narrower question.") from e
            except APIError as e:
                log.error("the model did not answer: %s", e)
                raise AssistantFailed("The language model does not answer at the moment.") from e
            run.spend.add(self._model, response.usage)
            span.set_attributes(
                {
                    "stop_reason": str(response.stop_reason),
                    "tokens.input": response.usage.input_tokens,
                    "tokens.cached": response.usage.cache_read_input_tokens or 0,
                    "tokens.output": response.usage.output_tokens,
                }
            )
        return response

    async def _request(self, messages: list[MessageParam]) -> Message:
        # The instructions and tools are the same for everybody, so they are cached apart from the
        # conversation, which is cached as it grows.
        return await self._client.messages.create(
            model=self._model,
            max_tokens=self._limits.output_tokens,
            system=[{"type": "text", "text": self._instructions, "cache_control": {"type": "ephemeral"}}],
            tools=_TOOLS,
            messages=messages,
            cache_control={"type": "ephemeral"},
            output_config={"effort": self._effort, "format": {"type": "json_schema", "schema": _DRAFT}},
        )

    async def _check(self, run: _Run, draft: Draft, question: str, today: date) -> tuple[list[Claim], list[Refused]]:
        names, people = await asyncio.to_thread(lambda: (run.toolbox.customers(), run.toolbox.people()))
        checker = ClaimChecker(run.evidence, question, today.isoformat(), names, people)
        return checker.check(draft.claims)

    async def _final(
        self, run: _Run, graph: PersonalGraph, passed: list[Claim], not_found: str | None, dropped: int
    ) -> Answer:
        if not passed and not not_found:
            not_found = "I found nothing that answers this with certainty."
        shown = await asyncio.to_thread(shown_evidence, graph, self._links, run.evidence, passed)
        return Answer(claims=passed, not_found=not_found, evidence=shown, dropped=dropped)


def graph_guide() -> str:
    """How to ask the graph: the language, examples, and everything that is in it."""
    return _prompt("graph.md").replace("{ontology}", as_text())


def _prompt(name: str) -> str:
    return (resources.files("customer_graph.assistant") / "prompts" / name).read_text()


async def _use(run: _Run, call: ToolUseBlock, *, may_look: bool) -> ToolResultBlockParam:
    with tracer.start_as_current_span("tool", set_span_in_context(run.span)) as span:
        span.set_attribute("tool", call.name)
        try:
            if not may_look:
                raise ToolFailed(OUT_OF_ROUNDS)
            text = await asyncio.to_thread(run.toolbox.call, call.name, call.input)
        except ToolFailed as e:
            span.set_attribute("failed", True)
            return {"type": "tool_result", "tool_use_id": call.id, "content": str(e), "is_error": True}
        return {"type": "tool_result", "tool_use_id": call.id, "content": text}


_TOOLS: list[ToolParam] = [
    {"name": t.name, "description": t.description, "input_schema": transform_schema(t.input), "strict": True}
    for t in TOOLS
]
_DRAFT = transform_schema(Draft)


def _first_message(question: str, graph: PersonalGraph, asker: Asker, earlier: Sequence[Turn]) -> str:
    who = asker.name + (f", {asker.title}" if asker.title else "")
    parts = [f"Today is {graph.version.as_of:%A, %Y-%m-%d}. The person who asks is {who}."]
    parts += [
        f"Earlier in this conversation they asked: {turn.question}\nThe answer was: {turn.answer}"
        for turn in earlier[-TURNS_REMEMBERED:]
    ]
    return "\n\n".join([*parts, f"Question: {question}"])


def _read_draft(messages: list[MessageParam]) -> Draft:
    """The answer stands in the last block of text. The schema was enforced, so a failure here
    means that the answer was cut off."""
    content: Any = messages[-1]["content"]
    texts = [block.text for block in content if block.type == "text"]
    try:
        return Draft.model_validate_json(texts[-1] if texts else "")
    except ValidationError as e:
        raise AssistantFailed("The language model gave an answer that could not be read. Please try again.") from e


def _what_to_correct(refused: Sequence[Refused]) -> str:
    problems = "\n".join(f"- {item.claim.text}\n  Problem: {item.reason}." for item in refused)
    return (
        f"These claims did not pass the comparison with their evidence:\n{problems}\n\n"
        "Correct them or leave them out, and give the whole answer again, including the claims that passed. "
        "You may look up what is missing."
    )


def _reason(stop_reason: str | None) -> str:
    if stop_reason == "refusal":
        return "The language model declined to answer this question."
    if stop_reason == "max_tokens":
        return "The answer became too long. Please ask a narrower question."
    log.error("unexpected stop: %s", stop_reason)
    return "The language model stopped before it had an answer. Please try again."


def _describe(tool: str, arguments: object) -> str:
    """What the person sees while waiting."""
    given: dict[str, Any] = arguments if isinstance(arguments, dict) else {}
    texts = {
        "find_customer": f"Looking for the customer {given.get('name', '')}",
        "customer_brief": f"Reading what is known about {given.get('customer_id', 'the customer')}",
        "query_graph": "Asking the graph",
        "search_documents": f"Searching documents for “{given.get('text', '')}”",
        "read_document": "Reading a document",
        "count_days": "Counting days",
    }
    return texts.get(tool, tool)[:160]
