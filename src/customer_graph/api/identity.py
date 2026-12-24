"""Who is asking. Every request carries a token from Microsoft Entra ID, and what the person may see
follows from their id and their groups in it. Nothing a request says about itself counts."""

import asyncio
import time
from dataclasses import dataclass
from typing import Any

import httpx2
import jwt
from pydantic import BaseModel, ValidationError

ALGORITHM = "RS256"
# Clocks differ a little.
LEEWAY_SECONDS = 60
# An unknown key makes the keys be read again, but not more often than this.
KEYS_AGAIN_SECONDS = 60


class NotSignedIn(Exception):
    """There is no valid token. The answer is 401."""


class NotAllowed(Exception):
    """The person is known and may not come in. The answer is 403, and the message is for them."""


class IdentityProviderDown(Exception):
    """Nobody can be let in, because the keys cannot be read."""


@dataclass(frozen=True, slots=True)
class Person:
    id: str
    name: str
    sign_in_name: str
    # The person's own id and those of all their groups.
    ids: frozenset[str]
    token_expires_at: int


class Addresses(BaseModel):
    """What an issuer publishes about itself."""

    issuer: str
    jwks_uri: str
    authorization_endpoint: str
    token_endpoint: str


class IdentityProvider:
    def __init__(self, http: httpx2.AsyncClient, issuer: str) -> None:
        self._http = http
        self._issuer = issuer.rstrip("/")
        self._addresses: Addresses | None = None
        self._keys: dict[str, jwt.PyJWK] = {}
        self._read_at = float("-inf")
        self._lock = asyncio.Lock()

    async def addresses(self) -> Addresses:
        if self._addresses is None:
            found = Addresses.model_validate(await self._get(f"{self._issuer}/.well-known/openid-configuration"))
            if found.issuer != self._issuer:
                raise IdentityProviderDown(f"{self._issuer} says that it is {found.issuer}")
            self._addresses = found
        return self._addresses

    async def key(self, key_id: str) -> jwt.PyJWK:
        if key_id not in self._keys:
            async with self._lock:
                if key_id not in self._keys and time.monotonic() - self._read_at > KEYS_AGAIN_SECONDS:
                    keys = jwt.PyJWKSet.from_dict(await self._get((await self.addresses()).jwks_uri)).keys
                    self._keys = {key.key_id: key for key in keys if key.key_id}
                    self._read_at = time.monotonic()
        if key_id not in self._keys:
            raise NotSignedIn("the token was signed with an unknown key")
        return self._keys[key_id]

    async def close(self) -> None:
        await self._http.aclose()

    async def _get(self, url: str) -> Any:
        try:
            response = await self._http.get(url)
            response.raise_for_status()
            return response.json()
        except (httpx2.HTTPError, ValueError, ValidationError) as e:
            raise IdentityProviderDown(f"cannot read {url}: {e}") from e


@dataclass(frozen=True, slots=True)
class Doorkeeper:
    provider: IdentityProvider
    issuer: str
    audience: str
    # The full name of the permission; a token holds only its last part.
    scope: str

    async def let_in(self, token: str) -> Person:
        claims = await self._claims(token)
        # Entra writes a permission as "Customers.Read". A token of a program has none, and a program
        # is nobody whose rights could decide what is shown.
        if self.scope.rpartition("/")[2] not in str(claims.get("scp", "")).split():
            raise NotAllowed("the token does not carry the permission to read customers")
        return Person(
            id=claims["oid"],
            name=claims.get("name", ""),
            sign_in_name=claims.get("preferred_username", ""),
            ids=frozenset([claims["oid"], *_groups(claims)]),
            token_expires_at=claims["exp"],
        )

    async def _claims(self, token: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
            key = await self.provider.key(str(header.get("kid")))
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=[ALGORITHM],
                audience=self.audience,
                issuer=self.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "aud", "iss", "oid"]},
            )
        except jwt.InvalidTokenError as e:
            raise NotSignedIn(str(e)) from e
        return claims


def _groups(claims: dict[str, Any]) -> list[str]:
    """Entra leaves the groups out when there are too many of them. Such a person would see less
    than they may and never learn why, so they are told."""
    if "groups" in claims.get("_claim_names", {}) or claims.get("hasgroups"):
        raise NotAllowed(
            "You are in more groups than fit into a sign-in. Ask your administrator to send only the groups "
            "that are assigned to this application."
        )
    groups = claims.get("groups")
    if not isinstance(groups, list) or not groups:
        raise NotAllowed("Your sign-in names no groups, so there is nothing you could be shown.")
    return [str(group) for group in groups]
