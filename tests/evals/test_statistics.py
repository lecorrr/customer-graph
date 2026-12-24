import pytest
from evals.statistics import share, wilson


@pytest.mark.parametrize(
    ("passed", "total", "low", "high"), [(19, 20, 0.7639, 0.9911), (20, 20, 0.8389, 1.0), (0, 10, 0.0, 0.2775)]
)
def test_the_interval_is_wilsons(passed, total, low, high):
    """Compared with published values of the formula."""
    assert wilson(passed, total) == pytest.approx((low, high), abs=1e-4)


@pytest.mark.parametrize(("passed", "total"), [(1, 0), (3, 2), (-1, 5)])
def test_nonsense_is_refused(passed, total):
    with pytest.raises(ValueError, match="is not a share"):
        wilson(passed, total)


def test_a_share_is_written_with_its_interval():
    assert share(45, 48) == "45 of 48 (94 %, 83-98 %)"
