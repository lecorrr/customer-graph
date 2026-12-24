"""Choices and ids that come out the same for the same seed, in the format of each system."""

import hashlib
import random
import uuid
from datetime import UTC, date, datetime, time, timedelta

BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
CASE_BITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"


def dice(seed: int, *topic: object) -> random.Random:
    """One stream of choices per topic, so a change in one part of the world leaves the rest alone."""
    return random.Random("|".join(map(str, (seed, *topic))))


def digest(*parts: object) -> bytes:
    return hashlib.sha256("|".join(map(str, parts)).encode()).digest()


def guid(*parts: object) -> str:
    return str(uuid.UUID(bytes=digest(*parts)[:16], version=4))


def sys_id(*parts: object) -> str:
    """A ServiceNow record id: 32 hexadecimal digits."""
    return digest(*parts).hex()[:32]


def graph_id(prefix: str, *parts: object) -> str:
    """An id as Microsoft Graph hands them out: opaque and long."""
    return prefix + "".join(BASE62[byte % 62] for byte in digest(prefix, *parts))


def salesforce_id(prefix: str, *parts: object) -> str:
    """15 characters whose first three name the object, and three that make them safe to compare
    ignoring case."""
    body = prefix + "".join(BASE62[byte % 62] for byte in digest(prefix, *parts)[:12])
    suffix = (
        CASE_BITS[sum(1 << bit for bit, char in enumerate(body[at : at + 5]) if char.isupper())] for at in (0, 5, 10)
    )
    return body + "".join(suffix)


def moment(rng: random.Random, day: date) -> datetime:
    """A time in working hours of that day."""
    return datetime.combine(day, time(7), tzinfo=UTC) + timedelta(seconds=rng.randrange(10 * 3600))


def between(rng: random.Random, first: date, last: date) -> date:
    return first + timedelta(days=rng.randint(0, max(0, (last - first).days)))


def workday(day: date) -> date:
    """The day itself, or the Monday after a weekend."""
    return day + timedelta(days=max(0, 7 - day.weekday()) if day.weekday() >= 5 else 0)
