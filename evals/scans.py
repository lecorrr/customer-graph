"""Measures what the OCR and the finder get out of scanned contracts, in worlds nobody tuned on.

The filter against specks and the patterns were made while looking at seed 7. Other seeds give other
contracts, numbers and noise. The scans are drawn by a program: real ones have stamps, folds and
handwriting, so this is a floor for the software and not a promise for a real archive."""

from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from customer_graph.documents import Tesseract, read_file, split_passages
from customer_graph.reading import RuleFinder
from customer_graph.reading.checks import check_terms
from customer_graph.reading.seen import Reading
from evals.company import today
from evals.statistics import share
from larkmoor.world import WorldSize, build_world
from larkmoor.world.model import Amendment, Contract, File

ORIGINAL = ("ends_on", "notice_days", "renewal_months", "uplift_cap_pct", "p1_response_hours")
CONTRACT = ("starts_on", "signed_on", "annual_fee", "currency")
CHANGED = ("signed_on", "notice_days", "uplift_cap_pct", "p1_response_hours")


@dataclass(frozen=True, slots=True)
class ScanResult:
    right: int
    missed: int
    wrong: int
    documents: int
    mistakes: tuple[str, ...] = ()


def read_scans(seeds: Sequence[int], now: datetime, customers_per_territory: int = 12) -> dict[int, ScanResult]:
    size = WorldSize(customers_per_territory=customers_per_territory)
    jobs = [(seed, size, now) for seed in seeds]
    with ProcessPoolExecutor(min(4, len(jobs))) as pool:
        return dict(zip(seeds, pool.map(_one_world, jobs), strict=True))


def _one_world(job: tuple[int, WorldSize, datetime]) -> ScanResult:
    seed, size, now = job
    world = build_world(seed, size)
    contracts = {contract.number: contract for contract in world.contracts}
    right, missed, mistakes, documents = 0, 0, [], 0
    for file in today(world.files, now):
        content = file.content() if file.site == "Contracts" and file.name.endswith(".pdf") else b""
        text = read_file(content, file.mime, Tesseract()) if content else None
        if text is None or not text.by_ocr:
            continue
        documents += 1
        passages = split_passages(text)
        found = check_terms(
            file.name, passages, RuleFinder().terms(Reading(file.item_id, file.name, "contract", passages))
        )
        for name, wanted in _wanted(file, contracts[file.name.split(" ")[0]]):
            got = found.values.get(name)
            if got is None:
                missed += 1
            elif _same(got, wanted):
                right += 1
            else:
                mistakes.append(f"seed {seed}, {file.name}: {name} is {wanted}, read as {got}")
    return ScanResult(right, missed, len(mistakes), documents, tuple(mistakes))


def _wanted(file: File, contract: Contract) -> Iterator[tuple[str, Any]]:
    if " Amendment " not in file.name:
        yield from ((name, getattr(contract.original, name)) for name in ORIGINAL)
        yield from ((name, getattr(contract, name)) for name in CONTRACT)
        return
    number = int(file.name.removesuffix(".pdf").rpartition(" ")[2])
    amendment: Amendment = next(a for a in contract.amendments if a.number == number)
    yield from ((name, value) for name in CHANGED if (value := getattr(amendment, name)) is not None)


def _same(got: object, wanted: object) -> bool:
    if isinstance(wanted, int | float):
        return float(str(got)) == float(wanted)
    return str(got) == str(wanted)


def table(results: dict[int, ScanResult]) -> str:
    right, missed, wrong, documents = (
        sum(numbers)
        for numbers in zip(*((r.right, r.missed, r.wrong, r.documents) for r in results.values()), strict=True)
    )
    seeds = ", ".join(map(str, results))
    return "\n".join(
        [
            f"{documents} scanned papers of {len(results)} invented companies (seeds {seeds}).",
            f"Terms read right: {share(right, right + missed + wrong)}. Missed: {missed}. Read wrong: {wrong}.",
            *(f"- {mistake}" for result in results.values() for mistake in result.mistakes),
        ]
    )
