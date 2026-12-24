"""Who is let in. The keys and addresses come from the simulated Entra ID."""

import time

import httpx2
import pytest

from customer_graph.api.identity import Doorkeeper, IdentityProvider, IdentityProviderDown, NotAllowed, NotSignedIn
from tests.entra import AUDIENCE, ISSUER, OTHER_KEY, SCOPE, Entra, token


@pytest.fixture
def entra() -> Entra:
    return Entra()


@pytest.fixture
def door(entra) -> Doorkeeper:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(entra.answer))
    return Doorkeeper(IdentityProvider(http, ISSUER), ISSUER, AUDIENCE, SCOPE)


async def test_a_person_is_known_by_their_id_and_groups(door):
    ada = await door.let_in(token())
    assert (ada.id, ada.name, ada.sign_in_name) == ("ada", "Ada", "ada@larkmoor.example")
    assert ada.ids == {"ada", "g1", "g2"}


@pytest.mark.parametrize(
    "bad",
    [
        "nonsense",
        token(iss="https://login.example/other/v2.0"),
        token(aud="another application"),
        token(exp=int(time.time()) - 3600),
        token(nbf=int(time.time()) + 3600),
        token(key=OTHER_KEY),
        token(kid="unknown"),
        token(key=None, algorithm="none"),
        token(key="a shared secret that is long enough for it", algorithm="HS256"),
        token(without=["oid"]),
        token(without=["exp"]),
    ],
    ids=["text", "issuer", "audience", "old", "early", "forged", "key", "none", "symmetric", "nobody", "endless"],
)
async def test_a_token_that_is_not_for_us_lets_nobody_in(door, bad):
    with pytest.raises(NotSignedIn):
        await door.let_in(bad)


@pytest.mark.parametrize(
    ("claims", "reason"),
    [
        ({"scp": "profile"}, "does not carry the permission"),
        ({"scp": "Customers.ReadWrite"}, "does not carry the permission"),
        ({"without": ["scp"], "roles": ["Customers.Read"]}, "does not carry the permission"),
        ({"without": ["groups"], "_claim_names": {"groups": "src1"}}, "more groups than fit"),
        ({"without": ["groups"], "hasgroups": True}, "more groups than fit"),
        ({"without": ["groups"]}, "names no groups"),
        ({"groups": []}, "names no groups"),
    ],
)
async def test_whoever_may_not_come_in_learns_why(door, claims, reason):
    with pytest.raises(NotAllowed, match=reason):
        await door.let_in(token(**claims))


async def test_keys_are_read_once_and_again_when_a_new_one_appears(door, entra, monkeypatch):
    await door.let_in(token())
    await door.let_in(token())
    assert entra.asked.count("/tenant/keys") == 1
    entra.keys = {"two": OTHER_KEY}
    monkeypatch.setattr("customer_graph.api.identity.KEYS_AGAIN_SECONDS", 0)
    assert (await door.let_in(token(key=OTHER_KEY, kid="two"))).id == "ada"


async def test_made_up_keys_do_not_make_us_ask_again_and_again(door, entra):
    for number in range(5):
        with pytest.raises(NotSignedIn):
            await door.let_in(token(kid=f"made up {number}"))
    assert entra.asked.count("/tenant/keys") == 1


async def test_without_the_identity_provider_nobody_comes_in(door, entra):
    entra.is_down = True
    with pytest.raises(IdentityProviderDown, match="cannot read"):
        await door.let_in(token())


async def test_an_issuer_that_calls_itself_something_else_is_not_trusted(door, entra):
    entra.issuer = "https://evil.example"
    with pytest.raises(IdentityProviderDown, match=r"says that it is https://evil\.example"):
        await door.let_in(token())
