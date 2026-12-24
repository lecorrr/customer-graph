"""An identity provider in a few lines: it publishes addresses and keys, and signs tokens."""

import time

import httpx2
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "https://login.example/tenant/v2.0"
AUDIENCE = "app-1"
SCOPE = "api://app-1/Customers.Read"
KEY, OTHER_KEY = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))


class Entra:
    """Publishes its addresses and keys, and counts how often it is asked."""

    def __init__(self) -> None:
        self.keys = {"one": KEY}
        self.asked: list[str] = []
        self.is_down = False
        self.issuer = ISSUER

    def answer(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request.url.path)
        if self.is_down:
            return httpx2.Response(503)
        if request.url.path.endswith("openid-configuration"):
            base = "https://login.example/tenant"
            names = {"authorization_endpoint": "authorize", "token_endpoint": "token", "jwks_uri": "keys"}
            return httpx2.Response(200, json={"issuer": self.issuer} | {k: f"{base}/{v}" for k, v in names.items()})
        to_jwk = jwt.algorithms.RSAAlgorithm.to_jwk
        keys = [
            to_jwk(key.public_key(), as_dict=True) | {"kid": name, "use": "sig", "alg": "RS256"}
            for name, key in self.keys.items()
        ]
        return httpx2.Response(200, json={"keys": keys})


def token(key=KEY, kid="one", algorithm="RS256", without=(), **changes) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER, "aud": AUDIENCE, "iat": now, "nbf": now, "exp": now + 600, "oid": "ada", "name": "Ada",
        "preferred_username": "ada@larkmoor.example", "scp": "profile Customers.Read", "groups": ["g1", "g2"],
    } | changes  # fmt: skip
    claims = {name: value for name, value in claims.items() if name not in without}
    return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": kid})
