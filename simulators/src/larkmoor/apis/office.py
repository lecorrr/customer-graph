"""What the simulated systems share: the world, the time, the passwords and the faults."""

import itertools
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime

from larkmoor.world import World
from larkmoor.world.model import Timeline, Version
from larkmoor.world.span import CLOSING, NOW

TENANT = "7a1c0f5e-52b4-4c0e-9d4f-2f6d1b8e3a10"
# Not secret: they open an invented company on this machine.
CLIENT_ID = "larkmoor-client"
CLIENT_SECRET = "larkmoor-secret"  # noqa: S105
TOKEN_SECONDS = 3600


class Refused(Exception):
    """An error answer in the words of the system that gives it."""

    def __init__(self, status: int, body: object, headers: dict[str, str] | None = None) -> None:
        super().__init__(f"{status}: {body}")
        self.status = status
        self.body = body
        self.headers = headers


@dataclass(slots=True)
class Office:
    world: World
    now: datetime = NOW
    # Where people reach it. Links to records and documents start like this.
    address: str = "http://127.0.0.1:8900"
    # Every n-th request is refused with 429, every m-th fails with 503; 0 switches it off.
    throttle_every: int = 0
    fail_every: int = 0
    _requests: Iterator[int] = field(default_factory=lambda: itertools.count(1))

    def move_to(self, now: datetime) -> None:
        if now < self.now:
            raise ValueError(f"the clock only moves forward; it is {self.now.isoformat()}")
        if now > CLOSING:
            raise ValueError(f"the world ends on {CLOSING.date()}")
        self.now = now

    def disturb(self) -> None:
        """Called for each request, so connectors meet the refusals they will meet in life."""
        number = next(self._requests)
        if self.throttle_every and number % self.throttle_every == 0:
            raise Refused(429, {"error": "too many requests"}, {"Retry-After": "0"})
        if self.fail_every and number % self.fail_every == 0:
            raise Refused(503, {"error": "service unavailable"})

    def visible[T](self, timelines: tuple[Timeline[T], ...]) -> list[tuple[str, datetime, Version[T]]]:
        """Key, creation time and current version of every record that exists by now."""
        found = []
        for timeline in timelines:
            version = timeline.at(self.now)
            if version:
                found.append((timeline.key, timeline.created_at, version))
        return found


def page_of[T](rows: list[T], start: int, size: int) -> tuple[list[T], int | None]:
    """One page and where the next one starts."""
    end = start + size
    return rows[start:end], end if end < len(rows) else None
