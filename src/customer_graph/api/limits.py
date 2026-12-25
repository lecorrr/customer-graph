"""How much one person may ask. The processes of one server count together, in a file. Each replica
counts for itself, so with two of them somebody can ask twice as much; the budget alert in Azure is
the limit that holds for all."""

import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

HOUR = 3600.0
AT_ONCE = 2
# Longer than any question may take. What still seems to run then belonged to a process that died.
FORGOTTEN_AFTER = 300.0
WAIT_SECONDS = 10


class TooMany(Exception):
    """The answer is 429."""

    def __init__(self, text: str, retry_after: int) -> None:
        super().__init__(text)
        self.retry_after = retry_after


class Allowance:
    def __init__(self, per_hour: int, file: Path, clock: Callable[[], float] = time.time) -> None:
        self._per_hour = per_hour
        self._file = file
        self._clock = clock
        with self._alone() as db:
            db.execute("CREATE TABLE IF NOT EXISTS questions (person TEXT, asked REAL, is_running INTEGER) STRICT")

    @contextmanager
    def one_question(self, person: str) -> Iterator[None]:
        number = self._start(person)
        try:
            yield
        finally:
            with self._alone() as db:
                db.execute("UPDATE questions SET is_running = 0 WHERE rowid = ?", (number,))

    def _start(self, person: str) -> int | None:
        now = self._clock()
        with self._alone() as db:
            db.execute("DELETE FROM questions WHERE asked <= ?", (now - HOUR,))
            questions = db.execute(
                "SELECT asked, is_running FROM questions WHERE person = ? ORDER BY asked", (person,)
            ).fetchall()
            if len(questions) >= self._per_hour:
                wait = int(HOUR - (now - questions[0][0])) + 1
                raise TooMany(f"You have asked {self._per_hour} questions within an hour.", wait)
            if sum(is_running for asked, is_running in questions if now - asked < FORGOTTEN_AFTER) >= AT_ONCE:
                raise TooMany(f"{AT_ONCE} of your questions are still being answered.", 10)
            return db.execute("INSERT INTO questions VALUES (?, ?, 1)", (person, now)).lastrowid

    @contextmanager
    def _alone(self) -> Iterator[sqlite3.Connection]:
        """A transaction in which nobody else can change the count between reading and writing it."""
        with closing(sqlite3.connect(self._file, timeout=WAIT_SECONDS, isolation_level=None)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db
