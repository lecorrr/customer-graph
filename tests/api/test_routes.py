import json

import pytest
from fastapi.routing import APIRoute, iter_route_contexts

from customer_graph.graph import GraphFailed, LeakPrevented
from tests.api.conftest import serving, signed_in
from tests.entra import token
from tests.fake_model import FakeModel, Reply, say, use
from tests.graph.small import LEGAL, SALES, SUPPORT

pytestmark = pytest.mark.graph
# Everything else needs a token. A new route is closed until somebody adds it here.
OPEN = {"/", "/healthz", "/readyz", "/v1/sign-in"}
QUESTION = {"question": "What is Norrland Liv worth?"}
BRIEF = use(("customer_brief", {"customer_id": "C-1"}))


def events(text: str) -> list[tuple[str, dict]]:
    found = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        found.append((fields["event"], json.loads(fields["data"])))
    return found


async def test_no_route_answers_without_a_token(graphs):
    async with serving(graphs, FakeModel()) as api:
        routes = [r for c in iter_route_contexts(api.app.routes) if isinstance(r := c.route, APIRoute)]
        closed = [(method, c.path) for c in iter_route_contexts(api.app.routes) for method in (c.methods or ())
                  if isinstance(c.route, APIRoute) and c.path not in OPEN]  # fmt: skip
        assert len(routes) > len(OPEN)
        assert len(closed) >= 6
        for method, path in closed:
            for headers in ({}, {"Authorization": "Bearer nonsense"}, {"Authorization": "Basic YTpi"}):
                answer = await api.request(method, path.replace("{customer_id}", "C-1"), headers=headers, json=QUESTION)
                assert answer.status_code == 401, (method, path)
                assert "Norrland" not in answer.text


async def test_a_program_and_a_person_with_too_many_groups_are_told_why_they_may_not(graphs):
    async with serving(graphs) as api:
        program = await api.get("/v1/customers", headers={"Authorization": f"Bearer {token(without=['scp'])}"})
        crowd = token(without=["groups"], _claim_names={"groups": "src1"})
        crowded = await api.get("/v1/customers", headers={"Authorization": f"Bearer {crowd}"})
    assert (program.status_code, crowded.status_code) == (403, 403)
    assert "more groups than fit" in crowded.json()["detail"]


async def test_the_same_address_shows_each_person_something_else(graphs):
    async with serving(graphs) as api:
        filled = {}
        for group in (SALES, SUPPORT, LEGAL):
            brief = (await api.get("/v1/customers/C-1", headers=signed_in(group))).json()
            filled[group] = {section["name"] for section in brief["sections"] if section["rows"]}
            assert brief["links"]["Customer/C-1"] == "https://crm.example/lightning/r/Account/001A/view"
        assert filled == {
            SALES: {"customer", "open_deals", "risk_signals"},
            SUPPORT: {"customer", "open_cases", "risk_signals"},
            LEGAL: {"customer", "contract"},
        }
        listed = (await api.get("/v1/customers", headers=signed_in(SALES))).json()
        assert [(c["name"], c["risk_points"], c["renewal"]) for c in listed] == [
            ("Norrland Liv", 15, "2027-02-01"), ("Alpen Vita", 0, None),
        ]  # fmt: skip


@pytest.mark.parametrize("path", ["/v1/customers/C-1", "/v1/customers/C-1/graph"])
async def test_what_may_not_be_seen_does_not_exist(graphs, path):
    async with serving(graphs) as api:
        stranger = await api.get(path, headers=signed_in("another group"))
        nobody = await api.get(path.replace("C-1", "C-99"), headers=signed_in(SALES))
    assert (stranger.status_code, nobody.status_code) == (404, 404)
    assert stranger.json() == nobody.json()


async def test_the_search_returns_passages_with_the_address_of_their_document(graphs):
    async with serving(graphs) as api:
        found = (await api.get("/v1/search", params={"q": "ninety days notice"}, headers=signed_in(LEGAL))).json()
        others = (await api.get("/v1/search", params={"q": "ninety days notice"}, headers=signed_in("x"))).json()
    assert (found[0]["document"], found[0]["url"]) == ("doc-1", "https://files.example/1")
    assert others == []


async def test_a_question_is_answered_step_by_step(graphs):
    model = FakeModel(
        BRIEF, lambda _: say(("It is worth 349,000 EUR.", [(next(iter(deals())), None)]))
    )  # fmt: skip

    def deals():
        return model.tool_results()[0]["content"]["open_deals"]

    async with serving(graphs, model) as api:
        answer = await api.post("/v1/ask", json=QUESTION, headers=signed_in(SALES))
    assert answer.headers["content-type"].startswith("text/event-stream")
    (step, about), (last, final) = events(answer.text)
    assert (step, about["text"], last) == ("step", "Reading what is known about C-1", "answer")
    assert final["answer"]["claims"][0]["text"] == "It is worth 349,000 EUR."
    assert final["usd"] == pytest.approx(0.016)


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ([Reply(stop="refusal")], "The language model declined to answer this question."),
        ([lambda _: 1 / 0], "The language model does not answer at the moment."),
        ([Reply(stop="tool_use", tokens=(None, None))], "Something went wrong on our side. It has been written down."),
    ],
)
async def test_a_failure_arrives_as_the_last_event_and_gives_nothing_away(graphs, script, message):
    async with serving(graphs, FakeModel(*script)) as api:
        answer = await api.post("/v1/ask", json=QUESTION, headers=signed_in(SALES))
    assert events(answer.text)[-1] == ("error", {"message": message})


async def test_questions_are_limited_per_person(graphs):
    model = FakeModel(*[say(not_found="Nothing.")] * 3)
    async with serving(graphs, model, per_hour=1) as api:
        first = await api.post("/v1/ask", json=QUESTION, headers=signed_in(SALES))
        second = await api.post("/v1/ask", json=QUESTION, headers=signed_in(SALES))
        other = await api.post("/v1/ask", json=QUESTION, headers=signed_in(SALES, person="ben"))
    assert (first.status_code, second.status_code, other.status_code) == (200, 429, 200)
    assert int(second.headers["retry-after"]) > 3500


@pytest.mark.parametrize(
    "body",
    [{}, {"question": "  "}, {"question": "x" * 2001}, {"question": "x", "role": "admin"},
     {"question": "x", "earlier": [{"question": "a", "answer": "b"}] * 4}],
)  # fmt: skip
async def test_a_question_that_is_no_question_costs_nothing(graphs, body):
    model = FakeModel()
    async with serving(graphs, model) as api:
        assert (await api.post("/v1/ask", json=body, headers=signed_in(SALES))).status_code == 422
    assert model.requests == []


async def test_without_a_model_everything_else_works(graphs):
    async with serving(graphs) as api:
        assert (await api.post("/v1/ask", json=QUESTION, headers=signed_in(SALES))).status_code == 503
        status = (await api.get("/v1/status", headers=signed_in(SALES))).json()
    assert status == {
        "graph": "customers:1", "as_of": "2026-12-14T06:00:00+00:00",
        "last_batches": {"salesforce": "20261214T060000Z"}, "can_answer": False,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("problem", "status"), [(GraphFailed("it is down"), 503), (LeakPrevented("doc-1"), 500), (KeyError("x"), 500)]
)
async def test_an_error_inside_says_nothing_about_the_inside(graphs, monkeypatch, problem, status):
    def fail(*_: object) -> None:
        raise problem

    monkeypatch.setattr("customer_graph.api.app.customer_list", fail)
    async with serving(graphs) as api:
        answer = await api.get("/v1/customers", headers=signed_in(SALES))
    assert answer.status_code == status
    assert str(problem) not in answer.text


async def test_the_browser_is_told_to_do_only_what_the_page_needs(graphs):
    async with serving(graphs) as api:
        page = await api.get("/")
        script = await api.get("/page/app.js")
        health = await api.get("/healthz")
    policy = page.headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "connect-src 'self' https://login.example;" in policy
    assert "unsafe" not in policy
    assert page.headers["x-content-type-options"] == "nosniff"
    assert (page.status_code, script.status_code, health.json()) == (200, 200, {"status": "ok"})


async def test_it_is_ready_only_with_a_graph(graphs, db):
    async with serving(graphs) as api:
        assert (await api.get("/readyz")).json() == {"status": "ok", "graph": "customers:1"}
        db.select_graph("customers:versions").delete()
        assert (await api.get("/readyz")).status_code == 503
