"""The ``larkmoor`` command: serve the simulated systems, or write down what is true."""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import uvicorn

from larkmoor.apis import Office, create_app
from larkmoor.truth import truth_at
from larkmoor.world import WorldSize, build_world
from larkmoor.world.span import NOW


def parse(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="larkmoor", description=__doc__)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--customers-per-territory", type=int, default=12)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="answer as Salesforce, Clari, Jira, ServiceNow and Microsoft Graph")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8900)
    serve.add_argument("--address", help="where people reach it, if that is not http://127.0.0.1:<port>")
    truth = commands.add_parser("truth", help="write the facts the evaluations score against")
    truth.add_argument("--out", type=Path, required=True)
    truth.add_argument("--at", type=datetime.fromisoformat, default=NOW)
    return parser.parse_args(arguments)


def main(arguments: list[str] | None = None) -> int:
    options = parse(arguments)
    world = build_world(options.seed, WorldSize(options.customers_per_territory))
    if options.command == "serve":
        office = Office(world, address=options.address or f"http://127.0.0.1:{options.port}")
        uvicorn.run(create_app(office), host=options.host, port=options.port, log_level="warning")
        return 0
    options.out.parent.mkdir(parents=True, exist_ok=True)
    options.out.write_text(json.dumps(truth_at(world, options.at), indent=1, ensure_ascii=False))
    print(f"wrote {options.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
