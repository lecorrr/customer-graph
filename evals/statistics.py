"""How sure one can be of a share that was counted on few cases."""

from math import ceil, floor, sqrt


def wilson(passed: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """The 95 % interval of a share. Unlike the textbook formula it also holds for 20 of 20."""
    if not 0 <= passed <= total or total == 0:
        raise ValueError(f"{passed} of {total} is not a share")
    share = passed / total
    below = 1 + z * z / total
    centre = (share + z * z / (2 * total)) / below
    half = z * sqrt(share * (1 - share) / total + z * z / (4 * total * total)) / below
    return max(0.0, centre - half), min(1.0, centre + half)


def share(passed: int, total: int) -> str:
    """Such as "45 of 48 (94 %, 83-98 %)"."""
    low, high = wilson(passed, total)
    # Rounded outwards, so that 811 of 811 does not look like a certainty.
    return f"{passed} of {total} ({100 * passed / total:.0f} %, {floor(100 * low)}-{ceil(100 * high)} %)"
