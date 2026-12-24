import pytest

from customer_graph.api.limits import HOUR, Allowance, TooMany


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def test_a_person_may_ask_so_many_questions_an_hour_and_others_are_not_affected():
    clock = Clock()
    allowance = Allowance(2, clock)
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


def test_two_questions_at_once_are_enough():
    allowance = Allowance(10, Clock())
    with (
        allowance.one_question("ada"),
        allowance.one_question("ada"),
        pytest.raises(TooMany, match="still being answered"),
        allowance.one_question("ada"),
    ):
        pass


def test_a_question_that_failed_does_not_block_the_next_one():
    allowance = Allowance(10, Clock())
    for _ in range(5):
        with pytest.raises(RuntimeError), allowance.one_question("ada"):
            raise RuntimeError
