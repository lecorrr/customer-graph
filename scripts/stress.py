"""How many people can use the demo at the same time, and does each of them still see only their own pages?

    python3 scripts/stress.py

Start the demo first: `make demo`. Then more and more people of the invented company open customers and search,
until the pages get slow or fail. At the end four times as many come, to see whether the app gets over it. It
takes five to seven minutes and ends with a short summary.

It needs Linux, Docker and Python 3.11 or newer, and installs nothing. It talks to this machine only, asks no
language model and changes no data, so it can be stopped with Ctrl+C at any time."""

import argparse
import asyncio
import csv
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import ceil, isnan, nan
from pathlib import Path
from random import Random
from typing import TextIO
from urllib.parse import quote, urlsplit

HOST, API_PORT, COMPANY_PORT = "127.0.0.1", 8000, 8900
SERVICES = ("api", "graph", "company")
# Git ignores this folder.
RUNS = Path(__file__).resolve().parent.parent / "evals" / "runs"

LEVELS = (50, 100, 200, 400, 800, 1600, 3200)
# The levels double. This many more are tried between the last good one and the first bad one.
STEPS_BETWEEN = 2
OVERLOAD = 4
# How long somebody reads a page before opening the next one: this on average, and up to a half more or less.
READING_SECONDS = 5.0
# People arrive one after the other. What happens before all are there and busy does not count.
ARRIVING_SECONDS = 1.5 * READING_SECONDS
SETTLING_SECONDS = 2.5
MEASURED_SECONDS = 20.0
# Nobody waits longer for a page.
GIVE_UP_SECONDS = 10.0
RECOVERY_SECONDS = 60.0

# A level is good if 95% of the pages come within this time, not more than 1% fail, and none is wrong.
SLOW_SECONDS = 1.0
MOST_FAILED = 0.01
# If other programs use more than this of the machine before the test, it says so.
MOST_BUSY_BEFORE = 0.15
# If this script's own clock is later than that, the script is too slow and not the app.
MOST_OWN_DELAY_SECONDS = 0.05

# From nine departments, because each of them may see something else.
STAFF = (
    "rupert.nakata", "saskia.novak", "rowan.pruitt", "selma.ekelund", "caleb.abara", "miles.iyer",
    "anders.loxley", "june.stroud", "imogen.sandoval", "nora.quist", "bram.whitlock", "callum.osei",
)  # fmt: skip
CUSTOMERS_EACH = 10
SEARCHES = (
    "When can they give notice?", "priority 1 response time", "annual fee", "What did we promise?",
    "price increase at the renewal", "data protection", "Who complained about the outage?", "late delivery",
)  # fmt: skip
# How often somebody opens which page.
MIX = {"list": 1, "customer": 2, "search": 1}


# The paths a browser asks for at the same time to show one page.
Page = tuple[str, ...]


class NotReady(Exception):
    """The test cannot run, and why."""


@dataclass(frozen=True, slots=True)
class Answer:
    body: bytes
    # Empty if the answer came and says 200.
    problem: str = ""


@dataclass(slots=True)
class Person:
    email: str
    headers: dict[str, str]
    # By their name in MIX.
    pages: dict[str, list[Page]] = field(default_factory=dict)
    # What each path answered while nobody else was there.
    right: dict[str, bytes] = field(default_factory=dict)

    def next_page(self, chance: Random) -> Page:
        [kind] = chance.choices(list(MIX), list(MIX.values()))
        return chance.choice(self.pages[kind])


@dataclass(frozen=True, slots=True)
class Demo:
    # The names of the containers, by service.
    containers: dict[str, str]
    people: list[Person]
    # How long the pages took while nobody else was there.
    alone: list[float]


@dataclass(frozen=True, slots=True)
class Visit:
    started: float
    email: str
    page: Page
    seconds: float
    problem: str = ""
    is_wrong: bool = False


@dataclass(slots=True)
class Readings:
    """What the machine did while the visits were counted."""

    cores: dict[str, list[float]] = field(default_factory=dict)
    megabytes: dict[str, list[float]] = field(default_factory=dict)
    # Of the whole machine, from 0 to 1.
    busy: float = nan
    own_delays: list[float] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Step:
    people: int
    visits: list[Visit]
    readings: Readings

    @property
    def failed(self) -> int:
        return sum(bool(visit.problem) for visit in self.visits)

    @property
    def wrong(self) -> int:
        return sum(visit.is_wrong for visit in self.visits)

    @property
    def pages_per_second(self) -> float:
        return len(self.visits) / MEASURED_SECONDS

    def ms(self, share: float) -> str:
        """The time in which this share of the pages came. Those that failed are counted on their own."""
        return in_ms(percentile([visit.seconds for visit in self.visits if not visit.problem], share))

    def cores(self, service: str) -> float:
        values = self.readings.cores.get(service, [])
        return sum(values) / len(values) if values else nan

    def megabytes(self, service: str) -> float:
        return max(self.readings.megabytes.get(service, [nan]))

    def trouble(self) -> str:
        """Why this level is not good. Empty if it is."""
        if percentile(self.readings.own_delays, 0.95) > MOST_OWN_DELAY_SECONDS:
            return "this script itself was too slow, so the line says nothing about the app"
        if not self.visits:
            return "nobody opened a page, so nothing was measured"
        if self.wrong:
            return f"wrong answers on {self.wrong} of {len(self.visits)} pages"
        if self.failed > MOST_FAILED * len(self.visits):
            return f"{self.failed / len(self.visits):.0%} of the pages failed"
        if percentile([visit.seconds for visit in self.visits], 0.95) > SLOW_SECONDS:
            return f"slow, 5% of the pages took longer than {self.ms(0.95)} ms"
        return ""

    def problems(self) -> list[str]:
        """The most frequent ones first."""
        found = Counter(visit.problem for visit in self.visits if visit.problem)
        return [f"{count} x {problem}" for problem, count in found.most_common(3)]


def percentile(values: Sequence[float], share: float) -> float:
    return sorted(values)[ceil(share * len(values)) - 1] if values else nan


def in_ms(seconds: float) -> str:
    return "-" if isnan(seconds) else f"{seconds * 1000:.0f}"


# Asking the app


async def ask(port: int, path: str, headers: Mapping[str, str], body: bytes = b"") -> Answer:
    """One request on a connection of its own. A browser would mostly need a new one too, because the app
    closes a connection on which nothing happened for five seconds."""
    lines = [f"{'POST' if body else 'GET'} {path} HTTP/1.1", "Connection: close", f"Content-Length: {len(body)}"]
    lines += [f"{name}: {value}" for name, value in headers.items()]
    try:
        reader, writer = await asyncio.open_connection(HOST, port)
        try:
            writer.write("\r\n".join(lines).encode() + b"\r\n\r\n" + body)
            return read_answer(await reader.read())
        finally:
            writer.close()
    except OSError as e:
        return Answer(b"", f"no connection: {e.strerror or type(e).__name__}")


def read_answer(raw: bytes) -> Answer:
    head, _, body = raw.partition(b"\r\n\r\n")
    if not head:
        return Answer(b"", "the connection was closed without an answer")
    length = re.search(rb"\r\ncontent-length: *(\d+)", head, re.IGNORECASE)
    if length is None or int(length[1]) != len(body):
        return Answer(b"", "the answer was cut off")
    status = int(head.split(None, 2)[1])
    return Answer(body) if status == 200 else Answer(b"", f"{status} {detail(body)}")


def detail(body: bytes) -> str:
    try:
        return str(json.loads(body)["detail"])
    except (ValueError, KeyError, TypeError):
        return body[:80].decode(errors="replace")


async def open_page(person: Person, page: Page) -> tuple[list[Answer], float]:
    started = time.monotonic()
    answers = await asyncio.gather(*(ask(API_PORT, path, person.headers) for path in page))
    return answers, time.monotonic() - started


def is_same(one: bytes, other: bytes) -> bool:
    if one == other:
        return True
    try:
        # The order of the fields may differ, the content may not.
        return bool(json.loads(one) == json.loads(other))
    except ValueError:
        return False


async def visit(person: Person, page: Page) -> Visit:
    started = time.monotonic()
    try:
        async with asyncio.timeout(GIVE_UP_SECONDS):
            answers, seconds = await open_page(person, page)
    except TimeoutError:
        return Visit(started, person.email, page, GIVE_UP_SECONDS, f"no answer within {GIVE_UP_SECONDS:.0f} s")
    problem = next((answer.problem for answer in answers if answer.problem), "")
    is_wrong = not problem and not all(
        is_same(answer.body, person.right[path]) for path, answer in zip(page, answers, strict=True)
    )
    return Visit(started, person.email, page, seconds, problem, is_wrong)


# Before the load


async def sign_in(name: str, sign_in_page: str) -> Person:
    """The invented company gives scripts a token beside its sign-in page. The token holds the address it was
    asked at, so the request carries the name of that page."""
    address = urlsplit(sign_in_page)
    email = f"{name}@larkmoor.example"
    path = address.path.removesuffix("/oauth2/v2.0/authorize") + "/dev/token"
    headers = {"Host": address.netloc, "Content-Type": "application/json"}
    answer = await ask(COMPANY_PORT, path, headers, json.dumps({"email": email}).encode())
    if answer.problem:
        raise NotReady(f"{email} cannot sign in: {answer.problem}")
    token = json.loads(answer.body)["access_token"]
    return Person(email, {"Host": f"{HOST}:{API_PORT}", "Authorization": f"Bearer {token}"})


async def look_around(person: Person, chance: Random) -> list[float]:
    """Remembers what this person should see, while nobody else is there, and says how long each page took.

    Every page is opened twice. If the two differed, comparing them under load would prove nothing."""
    everything = ("/v1/customers",)
    [listed], _ = await open_page(person, everything)
    if listed.problem:
        raise NotReady(f"{person.email} does not get the list of customers: {listed.problem}")
    customers = [f"/v1/customers/{quote(customer['id'], safe='')}" for customer in json.loads(listed.body)]
    chosen = chance.sample(customers, min(CUSTOMERS_EACH, len(customers)))
    person.pages = {
        "list": [everything],
        "customer": [(customer, f"{customer}/graph") for customer in chosen],
        "search": [(f"/v1/search?q={quote(text)}",) for text in SEARCHES],
    }
    times = []
    for page in [page for pages in person.pages.values() for page in pages] * 2:
        answers, seconds = await open_page(person, page)
        times.append(seconds)
        for path, answer in zip(page, answers, strict=True):
            if answer.problem:
                raise NotReady(f"{path} fails for {person.email} without any load: {answer.problem}")
            if not is_same(answer.body, person.right.setdefault(path, answer.body)):
                raise NotReady(f"{path} gives {person.email} two different answers without any load")
    return times


async def find_people(containers: dict[str, str]) -> Demo:
    where = await ask(API_PORT, "/v1/sign-in", {"Host": f"{HOST}:{API_PORT}"})
    if where.problem:
        raise NotReady(f"the app does not say where to sign in: {where.problem}")
    sign_in_page = json.loads(where.body)["authorization_endpoint"]
    people = [await sign_in(name, sign_in_page) for name in STAFF]
    # They choose the same pages in every run, so that two runs can be compared.
    alone = [seconds for person in people for seconds in await look_around(person, Random(person.email))]  # noqa: S311
    if len({person.right["/v1/customers"] for person in people}) == 1:
        raise NotReady("everybody sees the same customers, so a mixed-up answer would not be noticed")
    return Demo(containers, people, alone)


# The load


async def measure(demo: Demo, count: int) -> Step:
    """Lets this many people browse at the same time. There are more of them than accounts, so several share
    one: the app does not remember who asked before."""
    counted_from = time.monotonic() + ARRIVING_SECONDS + SETTLING_SECONDS
    until = counted_from + MEASURED_SECONDS
    visits: list[Visit] = []
    readings = Readings()
    await asyncio.gather(
        watch_containers(demo.containers, counted_from, until, readings),
        watch_machine(counted_from, until, readings),
        *(
            browse(demo.people[number % len(demo.people)], Random(f"{count}/{number}"), until, visits)  # noqa: S311
            for number in range(count)
        ),
    )
    # Before everybody is there, a page says nothing about the speed. A wrong one counts at any time.
    return Step(count, [visit for visit in visits if visit.started >= counted_from or visit.is_wrong], readings)


async def browse(person: Person, chance: Random, until: float, visits: list[Visit]) -> None:
    pause = chance.uniform(0, ARRIVING_SECONDS)
    while time.monotonic() + pause < until:
        await asyncio.sleep(pause)
        visits.append(await visit(person, person.next_page(chance)))
        pause = chance.uniform(0.5, 1.5) * READING_SECONDS


async def watch_containers(containers: Mapping[str, str], start: float, until: float, readings: Readings) -> None:
    services = {name: service for service, name in containers.items()}
    columns = "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}"
    await asyncio.sleep(start - time.monotonic())
    while time.monotonic() < until:
        text = await asyncio.to_thread(docker, "stats", "--no-stream", "--format", columns, *services)
        for name, cpu, memory in (line.split("\t") for line in text.splitlines()):
            # A container that is just starting shows "--".
            if (percent := re.match(r"[\d.]+", cpu)) and (used := re.match(r"([\d.]+)(\w+)", memory)):
                readings.cores.setdefault(services[name], []).append(float(percent[0]) / 100)
                readings.megabytes.setdefault(services[name], []).append(float(used[1]) * MEGABYTES[used[2]])


MEGABYTES = {"B": 2**-20, "KiB": 2**-10, "MiB": 1, "GiB": 2**10}


async def watch_machine(start: float, until: float, readings: Readings) -> None:
    await asyncio.sleep(start - time.monotonic())
    before = cpu_ticks()
    while (now := time.monotonic()) < until:
        await asyncio.sleep(0.05)
        readings.own_delays.append(time.monotonic() - now - 0.05)
    readings.busy = busy_since(before)


# The machine


def docker(*arguments: str) -> str:
    command = ["docker", *arguments]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603
    except FileNotFoundError as e:
        raise NotReady("there is no Docker on this machine") from e
    except subprocess.TimeoutExpired as e:
        raise NotReady(f"docker {arguments[0]} gave no answer within {e.timeout:.0f} s") from e
    if done.returncode:
        raise NotReady(f"docker {arguments[0]} says: {done.stderr.strip()}")
    # A container's log comes on both.
    return done.stdout + done.stderr if arguments[0] == "logs" else done.stdout


def running_containers() -> dict[str, str]:
    ours = "label=com.docker.compose.project=customer-graph"
    lines = docker("ps", "--filter", ours, "--format", '{{.Label "com.docker.compose.service"}} {{.Names}}')
    found = dict(line.split() for line in lines.splitlines())
    if missing := [service for service in SERVICES if service not in found]:
        raise NotReady(f"the demo is not running, {' and '.join(missing)} missing. Start it with `make demo`")
    return {service: found[service] for service in SERVICES}


def starts(containers: Mapping[str, str]) -> dict[str, str]:
    moments = docker("inspect", "--format", "{{.State.StartedAt}}", *containers.values()).splitlines()
    return dict(zip(containers, moments, strict=True))


def complaints(container: str, seconds: float) -> list[str]:
    """What the app wrote into its log within this time and is more than information."""
    found: Counter[str] = Counter()
    for line in docker("logs", "--since", f"{ceil(seconds)}s", container).splitlines():
        # The app writes JSON. Other lines come from libraries when they start.
        if line.startswith("{") and (entry := json.loads(line))["level"] != "INFO":
            found[f"{entry['level']}: {entry['message'][:160]}"] += 1
    return [f"{count} x {text}" for text, count in found.most_common(3)]


def cpu_ticks() -> tuple[int, int]:
    """How long all processors together were idle, and how long that is in all."""
    ticks = [int(value) for value in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return ticks[3] + ticks[4], sum(ticks)


def busy_since(before: tuple[int, int]) -> float:
    (idle_before, all_before), (idle, everything) = before, cpu_ticks()
    return 1 - (idle - idle_before) / (everything - all_before)


def about_machine(app: str) -> str:
    def find(pattern: str, file: str) -> str:
        found = re.search(pattern, Path(file).read_text())
        return found[1] if found else "?"

    processor = find(r"model name\s*: (.+)", "/proc/cpuinfo")
    gigabytes = int(find(r"MemTotal: +(\d+)", "/proc/meminfo")) / 2**20
    system = find(r'PRETTY_NAME="(.+)"', "/etc/os-release")
    server = docker("version", "--format", "{{.Server.Version}}").strip()
    ask_version = "from importlib.metadata import version; print(version('customer-graph'))"
    version = docker("exec", app, "python", "-c", ask_version).strip()
    return (
        f"{processor}, {os.cpu_count()} threads, {gigabytes:.0f} GB, {system}, Docker {server}, "
        f"customer-graph {version}"
    )


def most_people() -> int:
    """How many this script can play. Each needs up to two connections, and a program may open only so many."""
    import resource  # not on Windows, where main() has refused already

    _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    allowed = min(hard, 100_000) if hard > 0 else 100_000
    resource.setrlimit(resource.RLIMIT_NOFILE, (allowed, hard))
    return (allowed - 200) // 2


# The test


HEAD = """
                                  half     95%     99%      app     app    graph   graph    whole
people  pages/s  failed  wrong      ms      ms      ms    cores      MB    cores      MB  machine"""


class Report:
    """Shows each step as a line and keeps every page in a file."""

    def __init__(self, file: TextIO) -> None:
        self.compared = 0
        self.wrong = 0
        self._begun = time.monotonic()
        self._rows = csv.writer(file)
        self._rows.writerow(["people", "second", "person", "page", "ms", "problem"])

    def add(self, step: Step) -> Step:
        print(
            f"{step.people:>6} {step.pages_per_second:>8.1f} {step.failed:>7} {step.wrong:>6}"
            f" {step.ms(0.5):>7} {step.ms(0.95):>7} {step.ms(0.99):>7}"
            f" {step.cores('api'):>8.1f} {step.megabytes('api'):>7.0f}"
            f" {step.cores('graph'):>8.1f} {step.megabytes('graph'):>7.0f} {step.readings.busy:>8.0%}"
            f"  {step.trouble()}",
            flush=True,
        )
        for seen in step.visits:
            self.write(step.people, seen)
        return step

    def write(self, people: int, seen: Visit) -> None:
        self.compared += not seen.problem
        self.wrong += seen.is_wrong
        second = f"{seen.started - self._begun:.3f}"
        note = seen.problem or ("wrong" if seen.is_wrong else "")
        self._rows.writerow([people, second, seen.email, seen.page[0], in_ms(seen.seconds), note])


async def recover(demo: Demo, report: Report) -> float:
    """How long it takes until a customer's page is as quick again as it was alone."""
    person = demo.people[0]
    started = time.monotonic()
    while (waited := time.monotonic() - started) < RECOVERY_SECONDS:
        seen = await visit(person, person.pages["customer"][0])
        if seen.is_wrong:
            report.write(1, seen)
        elif not seen.problem and seen.seconds <= 2 * percentile(demo.alone, 0.95):
            return waited
        await asyncio.sleep(0.2)
    return nan


async def climb(demo: Demo, report: Report, levels: Sequence[int]) -> tuple[Step | None, Step | None]:
    """The highest level that is good, and the lowest that is not."""
    good: Step | None = None
    bad: Step | None = None
    for count in levels:
        step = report.add(await measure(demo, count))
        if step.trouble():
            bad = step
            break
        good = step
    for _ in range(STEPS_BETWEEN if bad else 0):
        assert bad is not None
        await recover(demo, report)
        step = report.add(await measure(demo, ((good.people if good else 0) + bad.people) // 2))
        good, bad = (good, step) if step.trouble() else (step, bad)
    return good, bad


async def test(levels: Sequence[int], file: TextIO) -> int:
    """0 if at least the first level is good. 1 if it is not, or if somebody got a wrong page."""
    most = most_people()
    if levels[-1] > most:
        raise NotReady(
            f"a program may open connections for only {most} people here, see `ulimit -Hn`. Fewer come with --people"
        )
    containers = running_containers()
    begun, started = time.monotonic(), starts(containers)
    print(about_machine(containers["api"]))
    before = cpu_ticks()
    await asyncio.sleep(2)
    if (busy := busy_since(before)) > MOST_BUSY_BEFORE:
        print(f"Other programs already use {busy:.0%} of this machine. Close them for a fair result.")
    print(f"{len(STAFF)} people sign in and look around first, one after the other.", flush=True)
    demo = await find_people(containers)
    views = len({person.right["/v1/customers"] for person in demo.people})
    print(f"They see {views} different lists of customers, so a mixed-up answer would be noticed.")
    print(f"Alone, half of the pages take {in_ms(percentile(demo.alone, 0.5))} ms at most.")
    print(
        f"\nNow more and more people come. Each opens a page every {READING_SECONDS:.0f} seconds.\n{HEAD}", flush=True
    )
    report = Report(file)
    good, bad = await climb(demo, report, levels)
    overload = None
    if bad:
        await recover(demo, report)
        print("\nAnd now far more than it can take:", flush=True)
        overload = report.add(await measure(demo, min(OVERLOAD * bad.people, most)))
    recovered = await recover(demo, report)

    print("\nSummary")
    for line in summary(good, bad, overload, recovered):
        print(line)
    print(f"Wrong pages: {report.wrong} of {report.compared} that came, compared with what the same person saw alone.")
    restarted = [service for service, moment in starts(demo.containers).items() if moment != started[service]]
    print(f"Containers that restarted: {', '.join(restarted) or 'none'}.")
    for text in complaints(demo.containers["api"], time.monotonic() - begun):
        print(f"In the app's log: {text}")
    return 1 if report.wrong or good is None else 0


def summary(good: Step | None, bad: Step | None, overload: Step | None, recovered: float) -> list[str]:
    lines = []
    if good:
        lines.append(
            f"Good up to {good.people} people at the same time. Each opened a page every {READING_SECONDS:.0f} s, "
            f"together {good.pages_per_second:.0f} a second. 95% came within {good.ms(0.95)} ms, 99% within "
            f"{good.ms(0.99)} ms."
        )
    if bad:
        lines.append(
            f"Not good any more at {bad.people}: {bad.trouble()}. The app used {bad.cores('api'):.1f} cores, the "
            f"graph {bad.cores('graph'):.1f}, and the whole machine was {bad.readings.busy:.0%} busy."
        )
        lines += [f"  {problem}" for problem in bad.problems()]
    else:
        lines.append("That was the last level, so the limit of the app is higher.")
    if overload:
        lines.append(
            f"With {overload.people} people: {overload.failed / len(overload.visits):.0%} of the pages failed, and "
            f"the app used at most {overload.megabytes('api'):.0f} MB of memory."
        )
        lines += [f"  {problem}" for problem in overload.problems()]
    lines.append(
        f"{RECOVERY_SECONDS:.0f} s after everybody had left, the app was still slow, wrong or out of reach."
        if isnan(recovered)
        else f"After everybody had left, a page was as quick as before within {max(1, ceil(recovered))} s."
    )
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--people", type=int, nargs="+", default=LEVELS, metavar="N", help="how many come, in steps")
    levels = sorted(parser.parse_args().people)
    if levels[0] < 1:
        parser.error("--people starts at 1")
    if sys.platform != "linux":
        print("cannot test: this script reads /proc, so it needs Linux", file=sys.stderr)
        return 2
    RUNS.mkdir(parents=True, exist_ok=True)
    pages = RUNS / f"stress-{time.strftime('%Y-%m-%d-%H%M%S')}.csv"
    try:
        with pages.open("w", newline="") as file:
            result = asyncio.run(test(levels, file))
    except NotReady as e:
        print(f"cannot test: {e}", file=sys.stderr)
        pages.unlink()
        return 2
    except KeyboardInterrupt:
        print("\nStopped. The test changes nothing, so there is nothing to clean up.")
        return 130
    print(f"Every page of the test is in {pages}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
