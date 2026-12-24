"""Access tokens of the simulated systems: signed, so a forged or old one is refused."""

import hashlib
import hmac
from datetime import datetime

from larkmoor.apis.office import TOKEN_SECONDS, Refused

KEY = b"simulated"


def issue(audience: str, now: datetime) -> str:
    expires = int(now.timestamp()) + TOKEN_SECONDS
    signature = hmac.new(KEY, f"{audience}.{expires}".encode(), hashlib.sha256).hexdigest()
    return f"{audience}.{expires}.{signature}"


def is_valid(token: str, audience: str, now: datetime) -> bool:
    try:
        claimed, expires, signature = token.split(".")
        in_time = int(expires) >= now.timestamp()
    except ValueError:
        return False
    expected = hmac.new(KEY, f"{claimed}.{expires}".encode(), hashlib.sha256).hexdigest()
    return claimed == audience and in_time and hmac.compare_digest(signature, expected)


def require(authorization: str | None, audience: str, now: datetime, body: object) -> None:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not is_valid(token, audience, now):
        raise Refused(401, body)
