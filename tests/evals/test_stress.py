"""The stress test says how many people are too many and that nobody saw a page of somebody else. Both mean
something only if it notices the opposite."""

import asyncio
import io

import pytest
import stress

PATH = "/v1/customers"
SEEN_ALONE = b'[{"id": "C-1204", "arr": 82000}]'


def http(body: bytes, status: str = "200 OK") -> bytes:
    return f"HTTP/1.1 {status}\r\ncontent-length: {len(body)}\r\n\r\n".encode() + body


@pytest.mark.parametrize(
    ("sent", "problem", "is_wrong"),
    [
        pytest.param(http(SEEN_ALONE), "", False, id="the same"),
        pytest.param(http(b'[{"arr": 82000, "id": "C-1204"}]'), "", False, id="fields in another order"),
        pytest.param(http(b'[{"id": "C-1204", "arr": null}]'), "", True, id="as somebody else sees it"),
        pytest.param(http(b"<html></html>"), "", True, id="no data at all"),
        pytest.param(http(SEEN_ALONE)[:-5], "the answer was cut off", False, id="cut off"),
        pytest.param(http(b'{"detail": "Later."}', "503 Service Unavailable"), "503 Later.", False, id="refused"),
        pytest.param(b"", "the connection was closed without an answer", False, id="closed"),
        pytest.param(None, "no answer within 0 s", False, id="too late"),
    ],
)
async def test_a_page_is_compared_with_what_the_person_saw_alone(monkeypatch, sent, problem, is_wrong):
    async def app(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        if sent is None:
            await reader.read()  # until the other side gives up
        else:
            writer.write(sent)
            await writer.drain()
        writer.close()

    if sent is None:
        monkeypatch.setattr(stress, "GIVE_UP_SECONDS", 0.1)
    async with await asyncio.start_server(app, stress.HOST, 0) as server:
        monkeypatch.setattr(stress, "API_PORT", server.sockets[0].getsockname()[1])
        seen = await stress.visit(stress.Person("somebody", {}, right={PATH: SEEN_ALONE}), (PATH,))
    assert (seen.problem, seen.is_wrong) == (problem, is_wrong)


def pages(count: int, seconds: float = 0.02, **more) -> list[stress.Visit]:
    return [stress.Visit(0.0, "somebody", (PATH,), seconds, **more)] * count


def step(visits: list[stress.Visit], *, people: int = 100, own_delay: float = 0.001) -> stress.Step:
    return stress.Step(people, visits, stress.Readings(own_delays=[own_delay] * 100))


@pytest.mark.parametrize(
    ("level", "trouble"),
    [
        pytest.param(step(pages(950) + pages(50, seconds=3)), "", id="one in twenty may be slow"),
        pytest.param(step(pages(949) + pages(51, seconds=3)), "slow, 5% of the pages", id="and not more"),
        pytest.param(step(pages(990) + pages(10, problem="503")), "", id="one in a hundred may fail"),
        pytest.param(step(pages(989) + pages(11, problem="503")), "1% of the pages failed", id="and not more either"),
        pytest.param(step(pages(999) + pages(1, is_wrong=True)), "wrong answers on 1 of 1000", id="none may be wrong"),
        pytest.param(step([]), "nobody opened a page", id="nothing was measured"),
        pytest.param(step(pages(1000), own_delay=0.2), "this script itself was too slow", id="its own fault"),
    ],
)
def test_what_makes_a_level_bad(level, trouble):
    assert level.trouble().startswith(trouble)
    assert bool(level.trouble()) == bool(trouble)


async def test_it_closes_in_on_the_number_of_people_that_is_too_much(monkeypatch):
    tried = []

    async def measure(demo, people):
        tried.append(people)
        return step(pages(100, seconds=0.02 if people <= 350 else 3), people=people)

    async def recover(demo, report):
        return 0.0

    monkeypatch.setattr(stress, "measure", measure)
    monkeypatch.setattr(stress, "recover", recover)
    good, bad = await stress.climb(None, stress.Report(io.StringIO()), [100, 200, 400, 800])
    assert tried == [100, 200, 400, 300, 350]
    assert (good.people, bad.people) == (350, 400)
