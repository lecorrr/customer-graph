"""The web application: the API, the MCP server and the page."""

import asyncio
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles

from customer_graph.api.envelope import Envelope, browser_headers
from customer_graph.api.identity import Doorkeeper, IdentityProviderDown, NotAllowed, NotSignedIn, Person
from customer_graph.api.limits import Allowance, TooMany
from customer_graph.api.mcp import mcp_app
from customer_graph.api.shapes import (
    AnswerEvent,
    Brief,
    CustomerLine,
    Edge,
    ErrorEvent,
    Node,
    Passage,
    Picture,
    Question,
    Section,
    SignInAddresses,
    Status,
    StepEvent,
)  # fmt: skip
from customer_graph.assistant import Asker, Assistant, AssistantFailed, Links, Step, Turn, look_up
from customer_graph.core.cypher import literal
from customer_graph.graph import (
    GraphFailed,
    Graphs,
    LeakPrevented,
    NoGraph,
    PersonalGraph,
    UnknownCustomer,
    customer_brief,
    customer_list,
    surroundings,
)  # fmt: skip

log = logging.getLogger(__name__)
PAGE = Path(__file__).parent / "page"
SOMETHING_WENT_WRONG = "Something went wrong on our side. It has been written down."


@dataclass(frozen=True, slots=True)
class Services:
    graphs: Graphs
    doorkeeper: Doorkeeper
    links: Links
    allowance: Allowance
    # None if no model is configured. Everything else works without one.
    assistant: Assistant | None
    page_client_id: str
    public_url: str


def create_app(services: Services) -> FastAPI:
    mounted, mcp_server = mcp_app(services.graphs, services.links, services.doorkeeper, services.public_url)
    headers: dict[str, str] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Without its identity provider nobody could come in, so the process does not start.
        addresses = await services.doorkeeper.provider.addresses()
        headers.update(browser_headers(addresses.token_endpoint, services.public_url.startswith("https://")))
        try:
            async with mcp_server.session_manager.run():
                yield
        finally:
            await services.doorkeeper.provider.close()

    app = FastAPI(title="Customer graph", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(Envelope, headers=lambda: headers)
    _add_error_answers(app)
    door = Door(services)
    app.include_router(_open_routes(services))
    app.include_router(_customers(services, door))
    app.include_router(_questions(services, door))
    app.mount("/page", StaticFiles(directory=PAGE), name="page")
    # Last, because it takes every path that is left.
    app.mount("/", mounted)
    return app


class Door:
    """Turns the token of a request into a person, and the person into their view of the graph."""

    def __init__(self, services: Services) -> None:
        self._services = services
        self._bearer = HTTPBearer(auto_error=False)

    async def person(self, request: Request) -> Person:
        given: HTTPAuthorizationCredentials | None = await self._bearer(request)
        if given is None:
            raise NotSignedIn("there is no token")
        return await self._services.doorkeeper.let_in(given.credentials)

    async def graph(self, request: Request) -> PersonalGraph:
        person = await self.person(request)
        return await asyncio.to_thread(self._services.graphs.for_person, person.ids)


def _open_routes(services: Services) -> APIRouter:
    api = APIRouter()

    @api.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(PAGE / "index.html")

    @api.get("/healthz")
    def is_running() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/readyz")
    def is_ready() -> dict[str, str]:
        """Whether there is a graph that could answer. It says nothing about what is in it."""
        return {"status": "ok", "graph": services.graphs.for_person([]).version.graph}

    @api.get("/v1/sign-in")
    async def where_to_sign_in() -> SignInAddresses:
        addresses = await services.doorkeeper.provider.addresses()
        return SignInAddresses(
            authorization_endpoint=addresses.authorization_endpoint,
            token_endpoint=addresses.token_endpoint,
            client_id=services.page_client_id,
            scope=services.doorkeeper.scope,
        )

    return api


def _customers(services: Services, door: Door) -> APIRouter:
    api = APIRouter(prefix="/v1")
    Mine = Annotated[PersonalGraph, Depends(door.graph)]

    @api.get("/status")
    def status(graph: Mine) -> Status:
        version = graph.version
        return Status(
            graph=version.graph,
            as_of=version.as_of.isoformat(),
            last_batches=dict(version.last_batches),
            can_answer=services.assistant is not None,
        )

    @api.get("/customers")
    def customers(graph: Mine) -> list[CustomerLine]:
        return [CustomerLine(**row) for row in customer_list(graph)]

    @api.get("/customers/{customer_id}")
    def brief(customer_id: str, graph: Mine) -> Brief:
        found = customer_brief(graph, customer_id)
        records = {
            (label, str(value))
            for rows in found.values()
            for row in rows.values
            for label, value in zip(rows.labels, row, strict=True)
            if label and value
        }
        links = look_up(graph, services.links, records)
        return Brief(
            sections=[
                Section(
                    name=name,
                    columns=list(rows.columns),
                    labels=list(rows.labels),
                    rows=[list(row) for row in rows.values],
                    is_cut_off=rows.is_cut_off,
                )
                for name, rows in found.items()
            ],
            links={
                f"{label}/{key}": url
                for (label, key), several in links.items()
                if (url := next((link.url for link in several if link.url), None))
            },
        )

    @api.get("/customers/{customer_id}/graph")
    def picture(customer_id: str, graph: Mine) -> Picture:
        nodes, edges = surroundings(graph, customer_id)
        if not nodes:
            raise UnknownCustomer(f"there is no customer {customer_id}")
        return Picture(nodes=[Node(**asdict(n)) for n in nodes], edges=[Edge(**asdict(e)) for e in edges])

    @api.get("/search")
    def search(
        graph: Mine, q: Annotated[str, Query(min_length=2, max_length=300)], customer_id: str | None = None
    ) -> list[Passage]:
        found = graph.search(q, customer_id)
        links = look_up(graph, services.links, {(p.parent_label, p.parent_id) for p in found})
        return [
            Passage(
                document=p.parent_id,
                title=p.title,
                text=p.text,
                page=p.page,
                date=p.happened_at[:10] if p.happened_at else None,
                url=next((link.url for link in links.get((p.parent_label, p.parent_id), [])), None),
            )
            for p in found
        ]

    return api


def _questions(services: Services, door: Door) -> APIRouter:
    api = APIRouter(prefix="/v1")
    Someone = Annotated[Person, Depends(door.person)]

    def one_question(person: Someone) -> Iterator[None]:
        if services.assistant is None:
            raise HTTPException(503, "No language model is configured, so questions cannot be answered.")
        with services.allowance.one_question(person.id):
            yield

    @api.post("/ask", response_class=EventSourceResponse, dependencies=[Depends(one_question)])
    async def ask(asked: Question, person: Someone) -> AsyncIterator[ServerSentEvent]:
        """What the assistant does, step by step, and then the answer or an error."""
        assert services.assistant is not None  # one_question has refused otherwise
        try:
            async for event, data in _answer(services.assistant, services.graphs, person, asked):
                yield ServerSentEvent(event=event, data=data)
        except (AssistantFailed, GraphFailed, NoGraph) as e:
            log.warning("no answer: %s", e, extra={"person": person.id})
            yield ServerSentEvent(event="error", data=ErrorEvent(message=str(e)))
        except Exception:
            # The status has been sent already, so the failure has to travel inside the stream.
            log.exception("a question failed", extra={"person": person.id})
            yield ServerSentEvent(event="error", data=ErrorEvent(message=SOMETHING_WENT_WRONG))

    return api


async def _answer(
    assistant: Assistant, graphs: Graphs, person: Person, asked: Question
) -> AsyncIterator[tuple[str, StepEvent | AnswerEvent]]:
    graph = await asyncio.to_thread(graphs.for_person, person.ids)
    asker = Asker(person.name, await asyncio.to_thread(_title, graph, person.id))
    earlier = [Turn(turn.question, turn.answer) for turn in asked.earlier]
    async for event in assistant.answer(asked.question, graph, asker, earlier):
        if isinstance(event, Step):
            yield "step", StepEvent(tool=event.tool, text=event.text)
            continue
        # Who asked and what it cost, but not what was asked.
        numbers: dict[str, Any] = {
            "claims": len(event.answer.claims),
            "refused": len(event.refused),
            "dropped": event.answer.dropped,
            "rounds": event.rounds,
            "seconds": round(event.seconds, 1),
            "usd": float(event.spend.usd),
        }
        log.info("question answered", extra=numbers | {"person": person.id, "prompt": assistant.prompt_version})
        yield "answer", AnswerEvent(answer=event.answer, seconds=event.seconds, usd=float(event.spend.usd))


def _title(graph: PersonalGraph, person_id: str) -> str | None:
    rows = graph.ask(f"MATCH (p:Person {{id: {literal(person_id)}}}) RETURN p.title").values
    return rows[0][0] if rows else None


def _add_error_answers(app: FastAPI) -> None:
    def answer(status: int, text: str, headers: dict[str, str] | None = None) -> JSONResponse:
        return JSONResponse({"detail": text}, status, headers=headers)

    @app.exception_handler(NotSignedIn)
    async def not_signed_in(_: Request, e: NotSignedIn) -> JSONResponse:
        log.info("refused: %s", e)
        return answer(401, "Please sign in.", {"WWW-Authenticate": "Bearer"})

    @app.exception_handler(NotAllowed)
    async def not_allowed(_: Request, e: NotAllowed) -> JSONResponse:
        log.warning("refused: %s", e)
        return answer(403, str(e))

    @app.exception_handler(TooMany)
    async def too_many(_: Request, e: TooMany) -> JSONResponse:
        return answer(429, str(e), {"Retry-After": str(e.retry_after)})

    @app.exception_handler(UnknownCustomer)
    async def unknown(_: Request, e: UnknownCustomer) -> JSONResponse:
        return answer(404, "There is no such customer, or none that you may see.")

    async def unavailable(_: Request, e: Exception) -> JSONResponse:
        log.error("unavailable: %s", e)
        return answer(503, "The customer graph cannot be read at the moment.")

    for kind in (NoGraph, GraphFailed, IdentityProviderDown):
        app.add_exception_handler(kind, unavailable)

    @app.exception_handler(LeakPrevented)
    async def leak(_: Request, e: LeakPrevented) -> JSONResponse:
        log.critical("a leak was prevented: %s", e)
        return answer(500, SOMETHING_WENT_WRONG)
