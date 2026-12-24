"""Turns runs into tables: how many, how sure, what it cost, and every failure in words."""

from collections import defaultdict
from collections.abc import Callable, Iterable
from decimal import Decimal
from statistics import median

from evals.ask import Attempt, Run
from evals.statistics import share


def report(run: Run) -> str:
    graded = [attempt for attempt in run.attempts if attempt.counts]
    if not graded:
        return "Nothing has been answered yet."
    setup = run.setup
    rounds = len({attempt.round for attempt in graded})
    leaking = sum(bool(attempt.leaks) for attempt in graded)
    lost = {(a.question, a.round) for a in run.attempts} - {(a.question, a.round) for a in graded}
    lines = [
        f"## {setup.model}, effort {setup.effort}, prompt {setup.prompt}",
        "",
        f"{len({a.question for a in graded})} questions, asked {rounds} time{'s' if rounds > 1 else ''}. "
        f"Answers with something the person may not see: {leaking}. "
        f"Not answered because of the network or the provider: {len(lost)}.",
        "",
        *_table("questions", graded, lambda a: "held out" if a.held_out else "development"),
        "",
        *_table("category", graded, lambda a: a.category),
        "",
        *_effort(graded, run.usd),
        "",
        "### What went wrong",
        "",
        *([_failure(attempt) for attempt in graded if not attempt.passed] or ["Nothing."]),
    ]
    return "\n".join(lines)


def _table(name: str, attempts: Iterable[Attempt], key: Callable[[Attempt], str]) -> list[str]:
    groups: dict[str, list[Attempt]] = defaultdict(list)
    for attempt in attempts:
        groups[key(attempt)].append(attempt)
    rows = [f"| {group} | {share(sum(a.passed for a in members), len(members))} |" for group, members in groups.items()]
    return [f"| {name} | right |", "|---|---|", *rows]


def _effort(attempts: list[Attempt], usd: Decimal) -> list[str]:
    answered = [attempt for attempt in attempts if attempt.outcome == "answered"]
    if not answered:
        return []
    seconds = sorted(attempt.seconds for attempt in answered)
    slow = seconds[min(len(seconds) - 1, int(0.95 * len(seconds)))]
    costs = [attempt.usd for attempt in attempts]
    claims = sum(len(attempt.answer.claims) for attempt in answered if attempt.answer)
    refused = sum(len(attempt.refused) for attempt in answered)
    dropped = sum(attempt.answer.dropped for attempt in answered if attempt.answer)
    return [
        f"- Time: {median(seconds):.0f} s in the middle, {slow:.0f} s for the slowest twentieth.",
        f"- Cost: ${usd:.2f} in all, ${sum(costs) / len(costs):.3f} for a question, ${max(costs):.2f} at most.",
        f"- Checks: {refused} claims sent back, {dropped} of them left out in the end, {claims} shown.",
    ]


def _failure(attempt: Attempt) -> str:
    held_out = ", held out" if attempt.held_out else ""
    said = " ".join(claim.text for claim in attempt.answer.claims) if attempt.answer else ""
    missing = f" Not found: {attempt.answer.not_found}" if attempt.answer and attempt.answer.not_found else ""
    return (
        f"- **{attempt.question}**{held_out} ({attempt.asker}): {attempt.text}  \n"
        f"  {'; '.join(attempt.problems)}  \n  > {said or '(no claims)'}{missing}"
    )
