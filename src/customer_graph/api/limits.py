"""How much one person may ask. Each replica counts for itself, so with three of them somebody can
ask up to three times as much; the budget alert in Azure is the limit that holds for all."""

import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager

HOUR = 3600.0
AT_ONCE = 2


class TooMany(Exception):
    """The answer is 429."""

    def __init__(self, text: str, retry_after: int) -> None:
        super().__init__(text)
        self.retry_after = retry_after


class Allowance:
    def __init__(self, per_hour: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._per_hour = per_hour
        self._clock = clock
        self._asked: defaultdict[str, deque[float]] = defaultdict(deque)
        self._running: defaultdict[str, int] = defaultdict(int)

    @contextmanager
    def one_question(self, person: str) -> Iterator[None]:
        now = self._clock()
        asked = self._asked[person]
        while asked and now - asked[0] >= HOUR:
            asked.popleft()
        if len(asked) >= self._per_hour:
            wait = int(HOUR - (now - asked[0])) + 1
            raise TooMany(f"You have asked {self._per_hour} questions within an hour.", wait)
        if self._running[person] >= AT_ONCE:
            raise TooMany(f"{AT_ONCE} of your questions are still being answered.", 10)
        asked.append(now)
        self._running[person] += 1
        try:
            yield
        finally:
            self._running[person] -= 1
            if not self._running[person]:
                del self._running[person]
