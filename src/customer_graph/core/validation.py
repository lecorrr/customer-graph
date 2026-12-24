"""What does not fit into a shape, in words that may be logged."""

from collections.abc import Callable

from pydantic import ValidationError

SHOWN = 5


def what_is_wrong(error: ValidationError, name: Callable[[str], str] = str) -> str:
    """Places and reasons, and never a value: it may be a password, or what a customer wrote."""
    found = error.errors(include_input=False, include_url=False, include_context=False)
    lines = [f"{name(place)}: {e['msg']}" if (place := ".".join(map(str, e["loc"]))) else e["msg"] for e in found]
    more = [f"and {len(lines) - SHOWN} more"] if len(lines) > SHOWN else []
    return "; ".join([*lines[:SHOWN], *more])
