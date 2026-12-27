"""The runner spends money, so it stops in time and never pays twice for the same answer."""

from dataclasses import replace
from decimal import Decimal

import httpx2
import pytest
from anthropic import APIConnectionError, AuthenticationError, RateLimitError
from evals.ask import ModelDenied, OtherSetup, Run, Setup, ask_all
from evals.facts import words
from evals.questions import Question
from evals.report import report

from customer_graph.assistant import Answer, Answered, AssistantFailed, Claim, Step
from customer_graph.models import Spend

SETUP = Setup(model="model-under-test", effort="medium", prompt="12ab", graph="g1", embedder="e1")


class Graphs:
    def for_person(self, ids):
        return ids


class Assistant:
    """Answers with what the test says, for ten cents each."""

    def __init__(self, **answers) -> None:
        self.answers, self.asked = answers, []

    async def answer(self, text, graph, asker):
        self.asked.append(text)
        yield Step("search_documents", "Searching")
        said = self.answers.get(text, "yes")
        spend = Spend(input_tokens=900, output_tokens=100, calls=2, usd=Decimal("0.10"))
        if isinstance(said, Exception):
            failure = AssistantFailed("no answer")
            failure.spend = spend
            raise failure from (None if type(said) is Exception else said)
        yield Answered(Answer(claims=[Claim(text=said, citations=[])], not_found=None, evidence=[]), spend, 1.5, 2)


@pytest.fixture
def asked(world) -> list[Question]:
    texts = ("a", "b", "c", "d")
    return [Question("test", world.staff[0], text, (words("yes"),), id=f"test-{text}") for text in texts]


async def go(path, assistant, asked, *, rounds=1, usd="100", at_once=1, setup=SETUP):
    run = Run.at(path, setup)
    await ask_all(run, assistant, Graphs(), asked, rounds=rounds, usd=Decimal(usd), at_once=at_once)
    return run


def refused(kind, status, text):
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.example"))
    return kind(text, response=response, body=None)


async def test_every_question_is_asked_as_often_as_wanted_and_written_down(tmp_path, asked):
    assistant = Assistant(b="no")
    run = await go(tmp_path / "runs/one.jsonl", assistant, asked, rounds=2, at_once=3)
    assert run.missing(asked, 2) == []
    assert sorted(assistant.asked) == ["a", "a", "b", "b", "c", "c", "d", "d"]
    kept = Run.read(run.path)
    assert kept.attempts == run.attempts
    assert {(a.question, a.round) for a in kept.attempts if not a.passed} == {("test-b", 1), ("test-b", 2)}
    assert (kept.usd, kept.attempts[0].calls, kept.attempts[0].seconds) == (Decimal("0.80"), 2, 1.5)


async def test_the_run_stops_when_the_money_is_spent_and_goes_on_later(tmp_path, asked):
    first = Assistant()
    run = await go(tmp_path / "run.jsonl", first, asked, usd="0.20")
    assert first.asked == ["a", "b"]
    assert [question.text for question, _ in run.missing(asked, 1)] == ["c", "d"]
    second = Assistant()
    run = await go(tmp_path / "run.jsonl", second, asked, usd="1")
    assert second.asked == ["c", "d"]
    assert run.usd == Decimal("0.40")


async def test_what_the_network_lost_is_asked_again_and_a_failure_of_the_assistant_is_not(tmp_path, asked):
    lost = APIConnectionError(request=httpx2.Request("POST", "https://api.example"))
    busy = refused(RateLimitError, 429, "too many requests")
    run = await go(tmp_path / "run.jsonl", Assistant(a=lost, b=Exception(), c=busy), asked)
    assert [a.outcome for a in run.attempts] == ["unreachable", "failed", "unreachable", "answered"]
    assert "the network or the provider: 2." in report(run)
    assert run.usd == Decimal("0.40"), "failures have been paid for as well"
    again = Assistant()
    run = await go(tmp_path / "run.jsonl", again, asked)
    assert again.asked == ["a", "c"]
    assert "| test | 3 of 4 (75 %, 30-96 %) |" in report(Run.read(run.path))
    assert "the network or the provider: 0." in report(run)
    assert "$0.60 in all" in report(run), "what was lost had a price too"


async def test_a_provider_that_denies_everything_ends_the_run_and_loses_no_answer(tmp_path, asked):
    """A wrong key would otherwise fail once for every question."""
    locked_out = Assistant(b=refused(AuthenticationError, 401, "invalid x-api-key"))
    with pytest.raises(ModelDenied, match="cannot be asked: invalid x-api-key"):
        await go(tmp_path / "run.jsonl", locked_out, asked)
    assert locked_out.asked == ["a", "b"]
    again = Assistant()
    run = await go(tmp_path / "run.jsonl", again, asked)
    assert again.asked == ["b", "c", "d"]
    assert [a.outcome for a in run.attempts] == ["answered", "denied", "answered", "answered", "answered"]


async def test_answers_of_another_setup_are_not_mixed_in(tmp_path, asked):
    await go(tmp_path / "run.jsonl", Assistant(), asked)
    with pytest.raises(OtherSetup, match="was made with"):
        await go(tmp_path / "run.jsonl", Assistant(), asked, setup=SETUP.model_copy(update={"prompt": "other"}))


async def test_the_report_names_every_failure(tmp_path, asked):
    run = await go(tmp_path / "run.jsonl", Assistant(c="no idea"), asked)
    text = report(run)
    assert "**test-c**" in text
    assert "does not say yes" in text
    assert "> no idea" in text
    assert "something the person may not see: 0" in text
    assert "$0.40 in all, $0.100 for a question" in text


async def test_answers_can_be_graded_again_when_a_grader_was_wrong(tmp_path, asked):
    run = await go(tmp_path / "run.jsonl", Assistant(b="no", c=Exception("no answer")), asked)
    assert [a.question for a in run.attempts if not a.passed] == ["test-b", "test-c"]
    now = [replace(question, expected=(words("no"),)) for question in asked]
    again = run.graded_again(now)
    # An answer that never came stays wrong, whatever the graders say.
    assert [a.question for a in again.attempts if not a.passed] == ["test-a", "test-c", "test-d"]
    assert again.usd == run.usd
    assert Run.read(run.path).attempts == run.attempts
    with pytest.raises(OtherSetup, match="test-a is not the question it was"):
        run.graded_again([replace(asked[0], text="A")])
