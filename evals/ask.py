"""Asks the assistant the questions and grades the answers. Every question costs money, so a run has
a ceiling, is written down answer by answer, and goes on where it stopped."""

import asyncio
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from anthropic import APIError, APIStatusError
from pydantic import BaseModel, ConfigDict

from customer_graph.assistant import Answer, Answered, Asker, Assistant, AssistantFailed
from customer_graph.graph import Graphs
from customer_graph.models import Spend
from evals.grading import leaks, problems
from evals.questions import Question
from evals.references import ids_of

# Longer than the assistant allows itself. This ends a call that hangs for good.
MOST_SECONDS = 240.0
# A wrong request, key, account, permission or model. The next question would get the same answer.
DENIED = (400, 401, 402, 403, 404)

type Outcome = Literal["answered", "failed", "unreachable", "denied"]


class Refusal(BaseModel):
    claim: str
    reason: str


class Attempt(BaseModel):
    """One question, asked once."""

    model_config = ConfigDict(extra="forbid")

    question: str
    round: int
    category: str
    held_out: bool
    asker: str
    text: str
    # Not "answered": nothing to grade. "failed" is the assistant's own doing and counts against it.
    # "unreachable" and "denied" are the network's or the provider's, and the question is asked again.
    outcome: Outcome
    problems: list[str]
    leaks: list[str]
    answer: Answer | None = None
    # What the checks sent back in the first draft.
    refused: list[Refusal] = []
    usd: Decimal = Decimal(0)
    seconds: float = 0
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def counts(self) -> bool:
        return self.outcome in ("answered", "failed")

    @property
    def passed(self) -> bool:
        return self.outcome == "answered" and not self.problems


class Setup(BaseModel):
    """What was measured. A run is only continued with exactly the same."""

    model_config = ConfigDict(extra="forbid")

    model: str
    effort: str
    prompt: str
    graph: str
    embedder: str


class OtherSetup(Exception):
    """The file holds the answers of another model, prompt or graph."""


class ModelDenied(Exception):
    """The provider lets us ask nothing: a wrong key, no credit, no such model."""


@dataclass(slots=True)
class Run:
    """The file of one run: the setup in the first line, then one line for each attempt."""

    path: Path
    setup: Setup
    attempts: list[Attempt]

    @classmethod
    def at(cls, path: Path, setup: Setup) -> "Run":
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(setup.model_dump_json() + "\n")
            return cls(path, setup, [])
        run = cls.read(path)
        if run.setup != setup:
            raise OtherSetup(f"{path} was made with {run.setup}, not with {setup}")
        return run

    @classmethod
    def read(cls, path: Path) -> "Run":
        first, *rest = path.read_text().splitlines()
        return cls(path, Setup.model_validate_json(first), [Attempt.model_validate_json(line) for line in rest])

    def add(self, attempt: Attempt) -> None:
        self.attempts.append(attempt)
        with self.path.open("a") as file:
            file.write(attempt.model_dump_json() + "\n")

    def missing(self, asked: Iterable[Question], rounds: int) -> list[tuple[Question, int]]:
        done = {(a.question, a.round) for a in self.attempts if a.counts}
        return [(q, number) for number in range(1, rounds + 1) for q in asked if (q.id, number) not in done]

    @property
    def usd(self) -> Decimal:
        return sum((attempt.usd for attempt in self.attempts), Decimal(0))

    def graded_again(self, asked: Iterable[Question]) -> "Run":
        """The same answers under the graders as they are now. The file stays as it is."""
        questions = {question.id: question for question in asked}
        attempts = []
        for attempt in self.attempts:
            question = questions.get(attempt.question)
            if question is None or question.text != attempt.text:
                raise OtherSetup(f"{attempt.question} is not the question it was")
            attempts.append(_grade(attempt.model_copy(), question))
        return Run(self.path, self.setup, attempts)


async def ask_all(
    run: Run, assistant: Assistant, graphs: Graphs, asked: Sequence[Question], *,
    rounds: int, usd: Decimal, at_once: int,
) -> None:  # fmt: skip
    """Asks what is still missing, until ``usd`` have been spent on the whole run."""
    waiting = iter(run.missing(asked, rounds))
    denied: list[str] = []

    async def work() -> None:
        # Whoever is asked while the last money goes still finishes: at most ``at_once`` questions more.
        while run.usd < usd and not denied and (item := next(waiting, None)):
            attempt = await _ask(assistant, graphs, *item)
            run.add(attempt)
            if attempt.outcome == "denied":
                denied.extend(attempt.problems)

    async with asyncio.TaskGroup() as group:
        for _ in range(at_once):
            group.create_task(work())
    if denied:
        raise ModelDenied(f"the model cannot be asked: {denied[0]}")


async def _ask(assistant: Assistant, graphs: Graphs, question: Question, number: int) -> Attempt:
    graph = await asyncio.to_thread(graphs.for_person, ids_of(question.asker))
    who = Asker(question.asker.name, question.asker.title)
    attempt = Attempt(
        question=question.id, round=number, category=question.category, held_out=question.held_out,
        asker=f"{who.name}, {who.title}", text=question.text, outcome="unreachable", problems=[], leaks=[],
    )  # fmt: skip
    try:
        async with asyncio.timeout(MOST_SECONDS):
            async for step in assistant.answer(question.text, graph, who):
                if isinstance(step, Answered):
                    return _graded(attempt, question, step)
    except AssistantFailed as failure:
        attempt.outcome, problem = _what_failed(failure)
        attempt.problems = [problem]
        return _paid(attempt, failure.spend or Spend())
    except TimeoutError:
        attempt.problems = [f"no end after {MOST_SECONDS:.0f} seconds"]
        return attempt
    raise AssertionError("the assistant ended without an answer and without an error")


def _what_failed(failure: AssistantFailed) -> tuple[Outcome, str]:
    cause = failure.__cause__
    if not isinstance(cause, APIError):
        return "failed", str(failure)
    denied = isinstance(cause, APIStatusError) and cause.status_code in DENIED
    return "denied" if denied else "unreachable", str(cause)


def _graded(attempt: Attempt, question: Question, answered: Answered) -> Attempt:
    attempt.outcome, attempt.answer = "answered", answered.answer
    attempt.refused = [Refusal(claim=refused.claim.text, reason=refused.reason) for refused in answered.refused]
    attempt.seconds = round(answered.seconds, 2)
    return _paid(_grade(attempt, question), answered.spend)


def _grade(attempt: Attempt, question: Question) -> Attempt:
    if attempt.answer:
        attempt.problems, attempt.leaks = problems(question, attempt.answer), leaks(question, attempt.answer)
    return attempt


def _paid(attempt: Attempt, spend: Spend) -> Attempt:
    attempt.usd, attempt.calls = spend.usd, spend.calls
    attempt.input_tokens, attempt.output_tokens = spend.input_tokens, spend.output_tokens
    return attempt
