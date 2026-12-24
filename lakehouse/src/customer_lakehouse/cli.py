"""``customer-lakehouse``: the steps a schedule runs, on this machine or in a Fabric notebook."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from customer_lakehouse.bronze import load_bronze
from customer_lakehouse.company import Company
from customer_lakehouse.gold import build_gold
from customer_lakehouse.gold.quality import Finding
from customer_lakehouse.lake import Lake, local_session
from customer_lakehouse.matching import match_customers
from customer_lakehouse.silver import load_silver, rebuild_silver
from customer_lakehouse.views import register_silver


def load(lake: Lake) -> int:
    """New batches into bronze, and from there into silver. Gives the number of new records."""
    count = load_bronze(lake)
    if lake.exists("bronze", "records"):
        load_silver(lake)
    return count


def publish(lake: Lake, company: Company, now: datetime) -> list[Finding]:
    """Takes in what landed since the last load, matches customers and builds gold as of ``now``."""
    load(lake)
    register_silver(lake)
    match_customers(lake, company)
    return build_gold(lake, now)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="customer-lakehouse", description=__doc__)
    parser.add_argument(
        "step",
        choices=["load", "rebuild", "publish"],
        help="load: new batches into bronze and silver; rebuild: silver anew from bronze; publish: load, then gold",
    )
    parser.add_argument("--data", type=Path, required=True, help="folder with files/ and tables/")
    parser.add_argument("--now", type=_moment, default=None, help="build gold as of this moment (ISO 8601)")
    parser.add_argument("--own-domain", help="mail domain of our own company (publish)")
    parser.add_argument(
        "--customer-site", action="append", default=[], help="SharePoint site with a folder per customer"
    )
    parser.add_argument("--cores", type=int, default=4)
    chosen = parser.parse_args(arguments)
    if chosen.step == "publish" and not (chosen.own_domain and chosen.customer_site):
        parser.error("publish needs --own-domain and at least one --customer-site")
    data = chosen.data.resolve()
    lake = Lake(local_session(cores=chosen.cores), str(data / "tables"), str(data / "files"))
    try:
        if chosen.step == "load":
            print(json.dumps({"new_records": load(lake)}))
        elif chosen.step == "rebuild":
            rebuild_silver(lake)
            print(json.dumps({"rebuilt": True}))
        else:
            company = Company(chosen.own_domain, tuple(chosen.customer_site))
            findings = publish(lake, company, chosen.now or datetime.now(UTC))
            tolerated = {f.rule: f"{f.broken} of {f.total}" for f in findings if f.broken}
            print(json.dumps({"checks_passed": len(findings), "tolerated": tolerated}))
    finally:
        lake.spark.stop()
    return 0


def _moment(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise argparse.ArgumentTypeError(f"{text} has no time zone")
    return moment


if __name__ == "__main__":
    raise SystemExit(main())
