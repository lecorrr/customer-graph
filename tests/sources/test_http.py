from collections.abc import Callable

import httpx2
import pytest

from customer_graph.sources import Api, ClientCredentials, SourceError

Handler = Callable[[httpx2.Request], httpx2.Response]


def api_for(handler: Handler, waits: list[float] | None = None, auth: httpx2.Auth | None = None) -> Api:
    client = httpx2.Client(transport=httpx2.MockTransport(handler), base_url="https://system.example", auth=auth)
    return Api(client, attempts=3, sleep=(waits if waits is not None else []).append)


def answers(*responses: httpx2.Response) -> Handler:
    queue = list(responses)
    return lambda _: queue.pop(0)


def test_a_busy_system_is_asked_again_after_the_time_it_names() -> None:
    waits: list[float] = []
    busy = httpx2.Response(429, headers={"Retry-After": "7"})
    api = api_for(answers(busy, httpx2.Response(200, json={"ok": True})), waits)
    assert api.get_json("/x") == {"ok": True}
    assert waits == [7.0]


def test_a_broken_connection_is_tried_again_and_then_reported() -> None:
    def broken(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    waits: list[float] = []
    with pytest.raises(SourceError, match=r"GET /x failed 3 times, last with ConnectError: refused"):
        api_for(broken, waits).get("/x")
    assert len(waits) == 2


def test_a_wrong_request_is_not_repeated_and_the_query_stays_out_of_the_message() -> None:
    waits: list[float] = []
    api = api_for(answers(httpx2.Response(400, text="bad\n field")), waits)
    with pytest.raises(SourceError, match="400 bad field") as refused:
        api.get("/x", {"token": "abc"})
    assert refused.value.status == 400
    assert "abc" not in str(refused.value)
    assert waits == []


def test_an_answer_that_is_not_json_names_the_address() -> None:
    api = api_for(answers(httpx2.Response(200, text="<html>")))
    with pytest.raises(SourceError, match=r"system\.example/x did not answer with JSON"):
        api.get_json("/x")


def sign_in_server(*tokens: str) -> tuple[Handler, list[str]]:
    """Accepts only the last of the tokens it gives out."""
    log: list[str] = []
    given = iter(tokens)

    def handle(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/token":
            log.append("sign in")
            return httpx2.Response(200, json={"access_token": next(given)})
        log.append(request.headers["Authorization"])
        accepted = request.headers["Authorization"] == f"Bearer {tokens[-1]}"
        return httpx2.Response(200 if accepted else 401, json={})

    return handle, log


def test_an_expired_token_is_replaced_once() -> None:
    handle, log = sign_in_server("old", "new")
    api = api_for(handle, auth=ClientCredentials("https://system.example/token", "id", "secret"))
    api.get("/x")
    api.get("/x")
    assert log == ["sign in", "Bearer old", "sign in", "Bearer new", "Bearer new"]


def test_a_token_that_stays_refused_is_an_error() -> None:
    handle, log = sign_in_server("a", "b", "c")
    api = api_for(handle, auth=ClientCredentials("https://system.example/token", "id", "secret"))
    with pytest.raises(SourceError, match="401"):
        api.get("/x")
    assert log.count("sign in") == 2


def test_a_busy_sign_in_is_tried_again() -> None:
    busy, token, fine = (
        httpx2.Response(503),
        httpx2.Response(200, json={"access_token": "t"}),
        httpx2.Response(200),
    )
    waits: list[float] = []
    auth = ClientCredentials("https://system.example/token", "id", "secret")
    assert api_for(answers(busy, token, fine), waits, auth).get("/x").status_code == 200
    assert len(waits) == 1


def test_a_failed_sign_in_does_not_show_the_secret() -> None:
    api = api_for(
        answers(httpx2.Response(401, json={})),
        auth=ClientCredentials("https://system.example/token", "id", "s3cret"),
    )
    with pytest.raises(SourceError, match=r"sign-in at https://system\.example/token failed: 401") as refused:
        api.get("/x")
    assert "s3cret" not in str(refused.value)
