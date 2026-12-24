"""An identity provider with the shape of Microsoft Entra ID, for signing in on one machine.

Instead of asking for a password it shows a list of the staff, so it must never run anywhere else.
The steps in between are the real ones: a code, a proof of possession, a signed token."""

import hashlib
import secrets
import time
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from html import escape
from typing import Annotated, Any
from urllib.parse import urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Form, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from larkmoor.apis.office import TENANT, Office, Refused
from larkmoor.world.model import Staff
from larkmoor.world.people import group_oid
from larkmoor.world.seeded import guid

Row = dict[str, Any]
API_CLIENT_ID = guid("api application")
KEY_ID = "larkmoor-1"
LOOPBACK = {"127.0.0.1", "localhost"}
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Sign in to Larkmoor</title>
<style>body{{font:15px/1.5 system-ui;max-width:46rem;margin:2rem auto;padding:0 1rem}}
a{{display:block;padding:.4rem .6rem;border-bottom:1px solid #ddd;color:inherit;text-decoration:none}}
a:hover{{background:#f2f4f8}}small{{color:#666}}</style>
<h1>Who are you?</h1><p>Larkmoor is invented, and so is everybody on this list. No password is asked.</p>{people}</html>"""


class SignIn(BaseModel):
    email: str
    # What Entra sends when somebody is in more groups than fit into a token.
    too_many_groups: bool = False


class Asked(BaseModel):
    """What an application asks for when it sends somebody here."""

    client_id: str
    redirect_uri: str
    state: str = ""
    code_challenge: str
    code_challenge_method: str = "S256"
    response_type: str = "code"
    scope: str = ""


@dataclass(frozen=True, slots=True)
class Code:
    person: Staff
    asked: Asked


class Issuer:
    def __init__(self) -> None:
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def keys(self) -> Row:
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        return {"keys": [{**public, "kid": KEY_ID, "use": "sig", "alg": "RS256"}]}

    def token(self, person: Staff, issuer: str, too_many_groups: bool = False) -> Row:
        now = int(time.time())
        claims: Row = {
            "aud": API_CLIENT_ID, "iss": issuer, "iat": now, "nbf": now, "exp": now + 3600,
            "name": person.name, "oid": person.oid, "preferred_username": person.sign_in_name, "scp": "Customers.Read",
            "sub": guid("subject", person.oid), "tid": TENANT, "ver": "2.0",
        }  # fmt: skip
        if too_many_groups:
            claims["_claim_names"] = {"groups": "src1"}
        else:
            claims["groups"] = [group_oid(group) for group in person.groups]
        signed = jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": KEY_ID})
        return {"token_type": "Bearer", "expires_in": 3600, "access_token": signed}


def issuer_of(request: Request) -> str:
    return f"{str(request.base_url).rstrip('/')}/entra/{TENANT}/v2.0"


def refused(problem: str, text: str) -> Refused:
    return Refused(400, {"error": problem, "error_description": text})


def router(office: Office) -> APIRouter:
    api = APIRouter(prefix=f"/entra/{TENANT}")
    issuer = Issuer()
    staff = {person.email: person for person in office.world.staff}

    @api.get("/v2.0/.well-known/openid-configuration")
    def configuration(request: Request) -> Row:
        base = issuer_of(request).removesuffix("/v2.0")
        return {
            "issuer": issuer_of(request),
            "jwks_uri": f"{base}/discovery/v2.0/keys",
            "token_endpoint": f"{base}/oauth2/v2.0/token",
            "authorization_endpoint": f"{base}/oauth2/v2.0/authorize",
            "response_types_supported": ["code"],
            "code_challenge_methods_supported": ["S256"],
        }

    @api.get("/discovery/v2.0/keys")
    def keys() -> Row:
        return issuer.keys()

    @api.post("/dev/token")
    def token(request: Request, sign_in: SignIn) -> Row:
        """A shortcut for tests and scripts, which have no browser."""
        if sign_in.email not in staff:
            raise refused("invalid_grant", "no such member of staff")
        return issuer.token(staff[sign_in.email], issuer_of(request), sign_in.too_many_groups)

    _add_browser_sign_in(api, staff, issuer)
    return api


def _add_browser_sign_in(api: APIRouter, staff: dict[str, Staff], issuer: Issuer) -> None:
    codes: dict[str, Code] = {}

    @api.get("/oauth2/v2.0/authorize", response_class=HTMLResponse)
    def authorize(asked: Annotated[Asked, Query()]) -> str:
        _check(asked)
        people = sorted(staff.values(), key=lambda person: (person.title, person.name))
        links = [
            f'<a href="authorize/as?{escape(urlencode({"email": person.email} | asked.model_dump()))}">'
            f"{escape(person.name)} <small>{escape(person.title)} · {escape(', '.join(person.groups))}</small></a>"
            for person in people
        ]
        return PAGE.format(people="".join(links))

    @api.get("/oauth2/v2.0/authorize/as")
    def choose(email: str, asked: Annotated[Asked, Query()]) -> RedirectResponse:
        _check(asked)
        if email not in staff:
            raise refused("invalid_request", "no such member of staff")
        code = secrets.token_urlsafe(24)
        codes[code] = Code(staff[email], asked)
        return RedirectResponse(f"{asked.redirect_uri}?{urlencode({'code': code, 'state': asked.state})}", 302)

    @api.post("/oauth2/v2.0/token")
    def exchange(
        request: Request,
        response: Response,
        code: Annotated[str, Form()],
        code_verifier: Annotated[str, Form()],
        client_id: Annotated[str, Form()],
        redirect_uri: Annotated[str, Form()],
    ) -> Row:
        # Entra allows this for pages that sign people in themselves.
        response.headers["Access-Control-Allow-Origin"] = request.headers.get("origin", "null")
        # A code works once.
        given = codes.pop(code, None)
        if given is None or (given.asked.client_id, given.asked.redirect_uri) != (client_id, redirect_uri):
            raise refused("invalid_grant", "the code is unknown, used, or was given to somebody else")
        proof = urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).rstrip(b"=").decode()
        if not secrets.compare_digest(proof, given.asked.code_challenge):
            raise refused("invalid_grant", "the verifier does not fit the challenge")
        return issuer.token(given.person, issuer_of(request))


def _check(asked: Asked) -> None:
    if urlsplit(asked.redirect_uri).hostname not in LOOPBACK:
        raise refused("invalid_request", "only addresses on this machine can be returned to")
    if asked.response_type != "code" or asked.code_challenge_method != "S256":
        raise refused("invalid_request", "only the code flow with S256 is supported")
