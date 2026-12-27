"""python -m evals search | read | scans | fair | rehearse | ask | report

What each one measures and needs is in README.md."""

import argparse
import asyncio
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from redis.exceptions import RedisError

from customer_graph import wiring
from customer_graph.assistant import Assistant, Links
from customer_graph.graph import RANKINGS, Graphs, MiniLm, ModelMissing, NoGraph
from customer_graph.models import async_client, client
from customer_graph.reading import FinderFailed, ModelFinder, RuleFinder
from customer_graph.settings import Settings, SettingsRefused, load_settings
from evals.ask import ModelDenied, OtherSetup, Run, Setup, ask_all
from evals.company import Company
from evals.questions import Question, questions
from evals.read import letters, read_all
from evals.read import table as letter_table
from evals.references import unfair
from evals.rehearsal import finds_nothing, knows
from evals.rehearsal import rehearse as play
from evals.report import report
from evals.scans import read_scans
from evals.scans import table as scan_table
from evals.search import DEPTHS, measure, searches
from evals.statistics import share
from larkmoor.world import build_world
from larkmoor.world.span import NOW


def search(chosen: argparse.Namespace) -> int:
    graphs, world = _graphs(load_settings()), build_world()
    asked = list(searches(Company(world, _as_of(graphs))))
    head = " | ".join(f"in the first {depth}" for depth in DEPTHS)
    for held_out in (False, True):
        half = [search for search in asked if search.held_out == held_out]
        for rankings in (*((ranking,) for ranking in RANKINGS), RANKINGS):
            hits = measure(half, graphs, rankings)
            name = f"{'held out' if held_out else 'development'}, by {' and '.join(rankings)}"
            print(f"\n| {name} | {head} |\n|---|{'---|' * len(DEPTHS)}")
            print("\n".join(hits.lines() if rankings == RANKINGS else hits.lines()[-1:]))
    return 0


def fair(chosen: argparse.Namespace) -> int:
    graphs, world = _graphs(load_settings()), build_world()
    asked = questions(world, _as_of(graphs))
    wrong = unfair(asked, graphs, world.staff)
    print("\n".join([*wrong, f"{len(asked)} questions, {len(wrong)} problems"]))
    return 1 if wrong else 0


def rehearse(chosen: argparse.Namespace) -> int:
    graphs = _graphs(load_settings())
    asked = questions(build_world(), _as_of(graphs))
    with TemporaryDirectory() as folder:
        best = asyncio.run(play(graphs, asked, knows(asked), "one that knows every answer", Path(folder) / "best"))
        none = asyncio.run(play(graphs, asked, finds_nothing, "one that finds nothing", Path(folder) / "none"))
    for run in (best, none):
        print(f"{run.setup.model}: {share(sum(a.passed for a in run.attempts), len(run.attempts))}")
    wrong = [attempt for attempt in best.attempts if not attempt.passed]
    for attempt in wrong:
        print(f"- {attempt.question}, {attempt.text!r}: {attempt.outcome}, {attempt.problems}, {attempt.refused}")
    return 1 if wrong else 0


def ask(chosen: argparse.Namespace) -> int:
    settings = load_settings()
    model = settings.model
    if model is None:
        print("CG_MODEL__… is needed: without a model there is nobody to ask", file=sys.stderr)
        return 2
    graphs, world = _graphs(settings), build_world()
    name = chosen.model or model.assistant
    assistant = Assistant(async_client(wiring.model_access(model)), name, Links(None, None, None), effort=chosen.effort)
    version = graphs.for_person([]).version
    setup = Setup(
        model=name, effort=chosen.effort, prompt=assistant.prompt_version, graph=version.publication,
        embedder=version.embedder,
    )  # fmt: skip
    asked = _spread(_half(questions(world, version.as_of), chosen.half), chosen.first)
    path = chosen.to or Path(f"evals/runs/{name}-{chosen.effort}-{assistant.prompt_version}-{chosen.half}.jsonl")
    run = Run.at(path, setup)
    try:
        asyncio.run(
            ask_all(run, assistant, graphs, asked, rounds=chosen.rounds, usd=chosen.usd, at_once=chosen.at_once)
        )
    finally:
        print(f"{report(run)}\n\nWritten to {path}. {_what_is_left(run, asked, chosen)}")
    return 0


def _what_is_left(run: Run, asked: list[Question], chosen: argparse.Namespace) -> str:
    left = len(run.missing(asked, chosen.rounds))
    if not left:
        return "Nothing is left to ask."
    more = f" with more than --usd {chosen.usd}" if run.usd >= chosen.usd else ""
    return f"Left to ask: {left}. The same command{more} goes on from here."


def read(chosen: argparse.Namespace) -> int:
    if chosen.model is None:
        print(letter_table("rules", read_all(RuleFinder(), letters())))
        return 0
    model = load_settings().model
    if model is None:
        print("CG_MODEL__… is needed: without a model there is nobody to ask", file=sys.stderr)
        return 2
    finder = ModelFinder(client(wiring.model_access(model)), chosen.model)
    print(letter_table(finder.name, read_all(finder, letters())))
    print(f"\nCost: ${finder.spend.usd:.3f} for {finder.spend.calls} calls.")
    return 0


def scans(chosen: argparse.Namespace) -> int:
    print(scan_table(read_scans(chosen.seeds, NOW)))
    return 0


def tell(chosen: argparse.Namespace) -> int:
    asked = questions(build_world(), NOW) if chosen.again else []
    for path in chosen.files:
        run = Run.read(path)
        print(report(run.graded_again(asked) if chosen.again else run), end="\n\n")
    return 0


def _graphs(settings: Settings) -> Graphs:
    return Graphs(wiring.graph_reader(settings), MiniLm(settings.embedding_model))


def _as_of(graphs: Graphs) -> datetime:
    return graphs.for_person([]).version.as_of


def _half(asked: list[Question], half: str) -> list[Question]:
    return asked if half == "all" else [q for q in asked if q.held_out == (half == "held-out")]


def _spread(asked: list[Question], number: int | None) -> list[Question]:
    """So many, from all kinds: the questions stand in the order of their kinds."""
    number = min(number or len(asked), len(asked))
    return [asked[i * len(asked) // number] for i in range(number)]


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals", description=__doc__)
    commands = parser.add_subparsers(required=True)
    commands.add_parser("search", help="is the right passage among the first hits?").set_defaults(run=search)
    reading = commands.add_parser("read", help="are promises and warning signs found in free letters?")
    reading.add_argument("--model", help="read with this model instead of the rules; costs money")
    reading.set_defaults(run=read)
    scanning = commands.add_parser("scans", help="are the terms of scanned contracts read right?")
    scanning.add_argument("--seeds", type=int, nargs="+", default=[11, 12, 13, 14])
    scanning.set_defaults(run=scans)
    commands.add_parser("fair", help="can every question be answered by who asks it?").set_defaults(run=fair)
    playing = commands.add_parser("rehearse", help="send two stand-ins for the model through the whole runner")
    playing.set_defaults(run=rehearse)
    asking = commands.add_parser("ask", help="ask the assistant and grade the answers; costs money")
    asking.add_argument("--model", help="instead of the assistant's model in the settings")
    asking.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    asking.add_argument("--half", default="development", choices=["development", "held-out", "all"])
    asking.add_argument("--first", type=int, help="only so many questions, of all kinds")
    asking.add_argument("--rounds", type=int, default=1, help="ask every question so often")
    asking.add_argument("--usd", type=Decimal, required=True, help="stop when this much has been spent")
    asking.add_argument("--at-once", type=int, default=4)
    asking.add_argument("--to", type=Path, help="the file of the run; an existing one is continued")
    asking.set_defaults(run=ask)
    telling = commands.add_parser("report", help="tables of finished runs")
    telling.add_argument("files", type=Path, nargs="+")
    telling.add_argument("--again", action="store_true", help="grade the answers again, with the graders of today")
    telling.set_defaults(run=tell)
    chosen = parser.parse_args(arguments)
    try:
        code: int = chosen.run(chosen)
    except (ModelDenied, FinderFailed, OtherSetup, SettingsRefused, NoGraph, ModelMissing, RedisError) as e:
        print(e, file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
