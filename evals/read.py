"""Measures how well promises and warning signs are found in letters that are worded freely.

The letters in ``letters.jsonl`` were written for this, half of them as traps: a wish, a refusal, a
date that was taken back, an ordinary complaint. The invented company's own mail follows templates,
and the rules were made for these. Here they show what they are worth without them."""

import json
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import escape
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from customer_graph.documents import read_mail, split_passages
from customer_graph.reading import Finder
from customer_graph.reading.checks import is_supported_concern, is_supported_promise
from customer_graph.reading.seen import ConcernKind, Kind, Reading
from evals.statistics import share

LETTERS = Path(__file__).with_name("letters.jsonl")


class ExpectedPromise(BaseModel):
    # Any of these words is enough: how much of the sentence names the feature is a matter of taste.
    feature: list[str]
    due: date


class Letter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Kind
    origin: str
    text: str
    promises: list[ExpectedPromise]
    concerns: list[ConcernKind]


class Read(BaseModel):
    """What was found in one letter, after the checks that also run in the product."""

    letter: str
    found: list[str]
    missed: list[str]
    invented: list[str]
    # What the checks refused, because the quote does not hold it.
    refused: int


def letters() -> list[Letter]:
    return [Letter.model_validate(json.loads(line)) for line in LETTERS.read_text().splitlines()]


def read_all(finder: Finder, asked: Sequence[Letter], at_once: int = 4) -> list[Read]:
    with ThreadPoolExecutor(at_once) as pool:
        return list(pool.map(lambda letter: _read(finder, letter), asked))


def _read(finder: Finder, letter: Letter) -> Read:
    body = "".join(f"<p>{escape(part)}</p>" for part in letter.text.split("\n\n"))
    passages = split_passages(read_mail(f"<html><body>{body}</body></html>"))
    reading = Reading(f"mail/{letter.id}", "Letter", letter.kind, passages)
    if letter.kind == "their mail":
        seen = finder.concerns(reading)
        kept = {concern.kind for concern in seen if is_supported_concern(passages, concern)}
        expected = set(letter.concerns)
        return Read(
            letter=letter.id, found=sorted(kept & expected), missed=sorted(expected - kept),
            invented=sorted(kept - expected), refused=len({c.kind for c in seen}) - len(kept),
        )  # fmt: skip
    promises = finder.promises(reading)
    made = [promise for promise in promises if is_supported_promise(passages, promise)]
    open_ones = list(letter.promises)
    found, invented = [], []
    for promise in made:
        match = next((e for e in open_ones if e.due == promise.due_on and _names(promise.feature, e)), None)
        text = f"{promise.feature}, {promise.due_on}"
        if match:
            open_ones.remove(match)
            found.append(text)
        else:
            invented.append(text)
    missed = [f"{expected.feature[0]}, {expected.due}" for expected in open_ones]
    refused = len(promises) - len(made)
    return Read(letter=letter.id, found=found, missed=missed, invented=invented, refused=refused)


def _names(feature: str, expected: ExpectedPromise) -> bool:
    return any(words.casefold() in feature.casefold() for words in expected.feature)


def table(name: str, results: Iterable[Read]) -> str:
    results = list(results)
    lines = [f"## {name}", "", "| letters | found | of what was reported, right | letters read without a mistake |"]
    lines.append("|---|---|---|---|")
    for prefix, title in (("ours", "promises in our letters"), ("theirs", "warning signs in theirs")):
        group = [result for result in results if result.letter.startswith(prefix)]
        found = sum(len(result.found) for result in group)
        expected = found + sum(len(result.missed) for result in group)
        reported = found + sum(len(result.invented) for result in group)
        clean = sum(not result.missed and not result.invented for result in group)
        right = share(found, reported) if reported else "nothing was reported"
        lines.append(f"| {title} | {share(found, expected)} | {right} | {share(clean, len(group))} |")
    lines += ["", f"Refused by the checks: {sum(result.refused for result in results)}."]
    for result in results:
        wrong = [f"missed {text}" for text in result.missed] + [f"invented {text}" for text in result.invented]
        lines += [f"- {result.letter}: {'; '.join(wrong)}"] if wrong else []
    return "\n".join(lines)
