"""The whole API over the small graph, with a scripted model and an identity provider of its own."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx2
import pytest

from customer_graph.api import Allowance, Doorkeeper, IdentityProvider, Services, create_app
from customer_graph.assistant import Assistant, Links
from customer_graph.graph import Graphs, publish_graph
from customer_graph.models import ASSISTANT_MODEL
from tests.entra import AUDIENCE, ISSUER, SCOPE, Entra, token
from tests.fake_model import FakeModel
from tests.graph.small import WordEmbedder, example

ADDRESS = "http://graph.example"
LINKS = Links(salesforce="https://crm.example", jira="https://jira.example", servicenow="https://desk.example")


def signed_in(*groups: str, person: str = "ada") -> dict[str, str]:
    return {"Authorization": f"Bearer {token(oid=person, groups=list(groups))}"}


@pytest.fixture
def graphs(db, tmp_path) -> Graphs:
    publish_graph(db, example(tmp_path).publish("first"), WordEmbedder())
    return Graphs(db, WordEmbedder())


@asynccontextmanager
async def serving(
    graphs: Graphs, model: FakeModel | None = None, per_hour: int = 100
) -> AsyncIterator[httpx2.AsyncClient]:
    provider = IdentityProvider(httpx2.AsyncClient(transport=httpx2.MockTransport(Entra().answer)), ISSUER)
    with TemporaryDirectory() as folder:
        services = Services(
            graphs=graphs,
            doorkeeper=Doorkeeper(provider, ISSUER, AUDIENCE, SCOPE),
            links=LINKS,
            allowance=Allowance(per_hour, Path(folder, "questions")),
            assistant=Assistant(model.client(), ASSISTANT_MODEL, LINKS) if model else None,
            page_client_id="page-1",
            public_url=ADDRESS,
        )
        app = create_app(services)
        client = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app, raise_app_exceptions=False), base_url=ADDRESS
        )
        async with app.router.lifespan_context(app), client:
            client.app = app
            yield client
