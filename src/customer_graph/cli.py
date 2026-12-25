"""``customer-graph``: refresh the graph, serve it, and look after it."""

import argparse
import asyncio
import json
import logging
import os
import sys
from collections.abc import Callable
from datetime import datetime
from functools import partial
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from fastapi import FastAPI
from redis.exceptions import RedisError

from customer_graph import wiring
from customer_graph.api import IdentityProviderDown, Services, create_app
from customer_graph.graph import MiniLm, ModelMissing, NoGraph, Versions, download_model, publish_graph
from customer_graph.landing import Landing
from customer_graph.pipeline import StepFailed, fetch, read_documents
from customer_graph.settings import Settings, SettingsRefused, load_settings
from customer_graph.sources import SourceError
from customer_graph.tables import NothingPublished
from customer_graph.telemetry import set_up_logging, set_up_tracing

log = logging.getLogger(__name__)
REFRESHED = "refresh finished"
# How `serve` tells the processes it starts where they count the questions together.
QUESTIONS_FILE = "CUSTOMER_GRAPH_QUESTIONS_FILE"
# A process without a sign of life for so long is replaced. Loading everything takes seconds, and on a busy
# machine many of them.
SIGN_OF_LIFE_SECONDS = 60


def refresh(settings: Settings, chosen: argparse.Namespace) -> int:
    """Everything from the systems to the live graph. Ends with 1 if a system did not answer."""
    now = settings.now()
    landing = Landing(wiring.file_store(settings))
    with wiring.Sources(settings, landing, now) as (directory, sources):
        fetched = fetch(sources, landing, now)
    with wiring.lakehouse(settings) as lakehouse:
        lakehouse.load()
        reader = wiring.document_reader(settings, landing.store)
        tables = wiring.tables(settings)
        reading = read_documents(tables, landing, reader, wiring.reading_sites(settings), settings.own_domain, now)
        lakehouse.publish(now)
    loaded = publish_graph(wiring.graph_database(settings), tables, MiniLm(settings.embedding_model))
    summary = {
        "fetched": fetched.records,
        "failed": fetched.failed,
        "unknown_names": sorted(directory.unknown),
        "documents_read": reading.read,
        "documents_failed": reading.failed,
        "findings_refused": len(reading.refused),
        "graph": loaded.version.graph if loaded else "unchanged",
    }
    # An alert in infra/modules/monitor.bicep waits for this line.
    log.info(REFRESHED, extra=summary)
    _show(**summary)
    return 1 if fetched.failed else 0


def publish(settings: Settings, chosen: argparse.Namespace) -> int:
    """Only the last step: the gold tables into the graph."""
    embedder = MiniLm(settings.embedding_model)
    loaded = publish_graph(wiring.graph_database(settings), wiring.tables(settings), embedder)
    if loaded is None:
        _show(graph="unchanged")
    else:
        _show(graph=loaded.version.graph, nodes=loaded.nodes, edges=loaded.edges, passages=loaded.passages)
    return 0


def serve(settings: Settings, chosen: argparse.Namespace) -> int:
    # The access log of uvicorn would hold the ids of customers.
    run = partial(uvicorn.run, host=chosen.host, port=chosen.port, log_config=None, access_log=False)
    with TemporaryDirectory(prefix="customer-graph-") as folder:
        questions = Path(folder, "questions")
        if chosen.processes == 1:
            run(create_app(wiring.services(settings, questions)))
        else:
            # Each process builds its own services. These only show whether anything is missing.
            asyncio.run(_check(wiring.services(settings, questions)))
            os.environ[QUESTIONS_FILE] = str(questions)
            run(
                "customer_graph.cli:web_app",
                factory=True,
                workers=chosen.processes,
                timeout_worker_healthcheck=SIGN_OF_LIFE_SECONDS,
            )
    return 0


def web_app() -> FastAPI:
    """What runs in each of several processes of ``serve``. The environment they inherit tells them
    everything they need."""
    return create_app(wiring.services(_prepare("serve"), Path(os.environ[QUESTIONS_FILE])))


def status(settings: Settings, chosen: argparse.Namespace) -> int:
    versions = Versions(wiring.graph_database(settings))
    live = versions.live()
    _show(
        live=live.graph,
        as_of=live.as_of.isoformat(),
        last_batches=dict(live.last_batches),
        others=[version.graph for version in versions.all() if version.number != live.number],
    )
    return 0


def roll_back(settings: Settings, chosen: argparse.Namespace) -> int:
    _show(live=Versions(wiring.graph_database(settings)).roll_back().graph)
    return 0


def fetch_model(settings: Settings, chosen: argparse.Namespace) -> int:
    download_model(settings.embedding_model)
    _show(model=str(settings.embedding_model))
    return 0


COMMANDS: dict[str, tuple[Callable[[Settings, argparse.Namespace], int], str]] = {
    "refresh": (refresh, "fetch what changed, read new documents, and publish a new version of the graph"),
    "publish": (publish, "put the last gold tables into the graph again"),
    "serve": (serve, "answer on the web: the page, the API and the MCP server"),
    "status": (status, "show the live version and how old its data is"),
    "roll-back": (roll_back, "make the version before the live one live again"),
    "download-model": (fetch_model, "fetch the embedding model and check its hash"),
}
ABOUT_PROCESSES = "so many processes share the work; each can use one processor and needs 0.4 GB of memory"
EXPECTED = (
    SourceError, StepFailed, NoGraph, NothingPublished, ModelMissing, SettingsRefused, wiring.SettingMissing,
    IdentityProviderDown, RedisError,
)  # fmt: skip


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="customer-graph", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, text) in COMMANDS.items():
        command = commands.add_parser(name, help=text, description=text)
        if name == "serve":
            command.add_argument("--host", default="127.0.0.1")
            command.add_argument("--port", type=int, default=8000)
            command.add_argument("--processes", type=_processes, default=1, metavar="N", help=ABOUT_PROCESSES)
    chosen = parser.parse_args(arguments)
    run, _ = COMMANDS[chosen.command]
    try:
        settings = _prepare(chosen.command)
        if run in (refresh, serve):
            log.info("customer-graph %s starts: %s", version("customer-graph"), chosen.command)
        return run(settings, chosen)
    except EXPECTED as e:
        print(f"customer-graph {chosen.command}: {e}", file=sys.stderr)
        return 2


def _prepare(command: str) -> Settings:
    """Reads the settings and decides where the log and the traces go."""
    settings = load_settings()
    set_up_logging(as_json=settings.log_format == "json")
    set_up_tracing(f"customer-graph-{command}", version("customer-graph"))
    return settings


async def _check(services: Services) -> None:
    """Fails where every process of a server would fail at its start, so that it is said only once."""
    await services.doorkeeper.provider.addresses()
    await services.doorkeeper.provider.close()


def _processes(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of processes; there has to be at least one")
    return int(text)


def _show(**values: object) -> None:
    print(json.dumps(values, indent=1, default=_as_text))


def _as_text(value: object) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)


if __name__ == "__main__":
    raise SystemExit(main())
