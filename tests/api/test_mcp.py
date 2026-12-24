"""The MCP server, asked by the official client."""

import json
from contextlib import asynccontextmanager

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from customer_graph.assistant import TOOLS
from tests.api.conftest import ADDRESS, serving, signed_in
from tests.entra import ISSUER, SCOPE, token
from tests.graph.small import LEGAL, SALES

pytestmark = pytest.mark.graph


@asynccontextmanager
async def connected(graphs, *groups):
    async with serving(graphs) as api:
        transport = httpx2.ASGITransport(app=api.app)
        http = httpx2.AsyncClient(transport=transport, base_url=ADDRESS, headers=signed_in(*groups))
        async with http, Client(streamable_http_client(f"{ADDRESS}/mcp", http_client=http)) as client:
            yield client


async def test_the_tools_are_those_of_the_assistant_and_only_read(graphs):
    async with connected(graphs, SALES) as client:
        tools = (await client.list_tools()).tools
    assert {tool.name for tool in tools} == {tool.name for tool in TOOLS}
    assert all(tool.annotations.read_only_hint for tool in tools)
    query = next(tool for tool in tools if tool.name == "query_graph")
    assert "(:Customer)" in query.description, "the caller's model learns what is in the graph"


async def test_a_tool_shows_what_the_person_may_see_and_where_it_comes_from(graphs):
    price = {"cypher": "MATCH (o:Opportunity)-[:PRICED_AT]->(p:Price) RETURN o.id, p.amount, p.currency"}
    async with connected(graphs, SALES) as client:
        found = json.loads((await client.call_tool("query_graph", price)).content[0].text)
    assert found["found"]["rows"] == {"E1": {"o.id": "O-1", "p.amount": 349000, "p.currency": "EUR"}}
    assert found["sources"] == {
        "E1": [{"title": "Renewal", "url": "https://crm.example/lightning/r/Opportunity/006A/view"}]
    }
    async with connected(graphs, LEGAL) as client:
        nothing = json.loads((await client.call_tool("query_graph", price)).content[0].text)
    assert "nothing this person may see" in nothing["found"]["rows"]["E1"]


async def test_a_wrong_call_comes_back_as_an_error_the_caller_can_read(graphs):
    async with connected(graphs, SALES) as client:
        result = await client.call_tool("query_graph", {"cypher": "MATCH (c:Customer) DELETE c"})
    assert result.is_error


async def test_without_a_token_the_answer_says_where_to_sign_in(graphs):
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    accept = {"Accept": "application/json, text/event-stream"}
    async with serving(graphs) as api:
        refused = await api.post("/mcp", json=call, headers=accept)
        told = refused.headers["www-authenticate"]
        metadata = (await api.get("/.well-known/oauth-protected-resource/mcp")).json()
        crowd = token(without=["groups"], hasgroups=True)
        crowded = await api.post("/mcp", json=call, headers=accept | {"Authorization": f"Bearer {crowd}"})
        rebound = await api.post("/mcp", json=call, headers=accept | signed_in(SALES) | {"Host": "evil.example"})
    assert refused.status_code == 401
    assert f"{ADDRESS}/.well-known/oauth-protected-resource/mcp" in told
    assert metadata["authorization_servers"] == [ISSUER]
    assert metadata["scopes_supported"] == [SCOPE]
    assert crowded.status_code == 403
    assert rebound.status_code == 421
