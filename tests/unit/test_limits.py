from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from customer_graph.api.limits import FORGOTTEN_AFTER, HOUR, Allowance, TooMany


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def file(tmp_path):
    return tmp_path / "questions"


def test_a_person_may_ask_so_many_questions_an_hour_and_others_are_not_affected(file):
    clock = Clock()
    allowance = Allowance(2, file, clock)
    for _ in range(2):
        with allowance.one_question("ada"):
            pass
    with pytest.raises(TooMany, match="2 questions within an hour") as refused, allowance.one_question("ada"):
        pass
    assert refused.value.retry_after == HOUR + 1
    with allowance.one_question("ben"):
        pass
    clock.now = HOUR
    with allowance.one_question("ada"):
        pass


def test_two_questions_at_once_are_enough(file):
    allowance = Allowance(10, file, Clock())
    with (
        allowance.one_question("ada"),
        allowance.one_question("ada"),
        pytest.raises(TooMany, match="still being answered"),
        allowance.one_question("ada"),
    ):
        pass


def test_a_question_that_failed_does_not_block_the_next_one(file):
    allowance = Allowance(10, file, Clock())
    for _ in range(5):
        with pytest.raises(RuntimeError), allowance.one_question("ada"):
            raise RuntimeError


def test_the_processes_of_one_server_count_together(file):
    one, other = Allowance(3, file, Clock()), Allowance(3, file, Clock())
    with one.one_question("ada"), other.one_question("ada"):
        for process in (one, other):
            with pytest.raises(TooMany, match="still being answered"), process.one_question("ada"):
                pass
    with one.one_question("ada"):
        pass
    with pytest.raises(TooMany, match="3 questions within an hour"), other.one_question("ada"):
        pass


def test_of_many_questions_at_the_same_moment_only_two_are_let_in(file):
    """Between reading the count and writing it, nobody else may read it."""
    allowance, together = Allowance(100, file), Barrier(8)

    def ask(person: str) -> bool:
        together.wait()
        try:
            with allowance.one_question(person):
                together.wait()
                return True
        except TooMany:
            together.wait()
            return False

    with ThreadPoolExecutor(8) as crowd:
        for number in range(20):
            assert sum(crowd.map(ask, [f"person {number}"] * 8)) == 2


def test_a_process_that_died_does_not_block_a_person_for_long(file):
    clock = Clock()
    died = [Allowance(10, file, clock).one_question("ada") for _ in range(2)]
    for question in died:
        question.__enter__()
    with pytest.raises(TooMany, match="still being answered"), Allowance(10, file, clock).one_question("ada"):
        pass
    clock.now = FORGOTTEN_AFTER
    with Allowance(10, file, clock).one_question("ada"):
        pass
