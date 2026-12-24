"""A stand-in for the Messages API that plays a script. It checks what the real API would refuse:
unknown tools, results without their call, and a history that was changed afterwards."""

import json
from collections.abc import Callable
from itertools import pairwise
from typing import Any

import httpx2
from anthropic import AsyncAnthropic

Body = dict[str, Any]
Play = Callable[[Body], "Reply"]


class Reply:
    def __init__(self, *content: Body, stop: str, tokens: tuple[int, int] = (1000, 200)) -> None:
        self.content = list(content)
        self.stop = stop
        self.tokens = tokens


def use(*calls: tuple[str, Body]) -> Reply:
    """The model calls tools."""
    blocks = [
        {"type": "tool_use", "id": f"toolu_{i}_{name}", "name": name, "input": given}
        for i, (name, given) in enumerate(calls)
    ]
    return Reply({"type": "thinking", "thinking": "", "signature": "signed"}, *blocks, stop="tool_use")


def say(*claims: tuple[str, list[tuple[str, str | None]]], not_found: str | None = None) -> Reply:
    """The model answers. A claim is its text and pairs of evidence id and quote."""
    draft = {
        "claims": [
            {"text": text, "citations": [{"evidence": key, "quote": quote} for key, quote in cited]}
            for text, cited in claims
        ],
        "not_found": not_found,
    }
    return Reply({"type": "text", "text": json.dumps(draft)}, stop="end_turn")


class FakeModel:
    def __init__(self, *script: Reply | Play) -> None:
        self._script = list(script)
        self.requests: list[Body] = []

    def client(self) -> AsyncAnthropic:
        transport = httpx2.MockTransport(self._answer)
        return AsyncAnthropic(api_key="test", max_retries=0, http_client=httpx2.AsyncClient(transport=transport))

    def tool_results(self, request: int = -1) -> list[Body]:
        """What the tools gave back before the given request, decoded."""
        blocks = self.requests[request]["messages"][-1]["content"]
        return [_decoded(block) for block in blocks if block["type"] == "tool_result"]

    def _answer(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self._check(body)
        self.requests.append(body)
        if not self._script:
            raise AssertionError("the script is over, and the model was asked once more")
        play = self._script.pop(0)
        reply = play if isinstance(play, Reply) else play(body)
        return httpx2.Response(
            200,
            json={
                "id": f"msg_{len(self.requests)}",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": reply.content,
                "stop_reason": reply.stop,
                "stop_sequence": None,
                "usage": {"input_tokens": reply.tokens[0], "output_tokens": reply.tokens[1]},
            },
        )

    def _check(self, body: Body) -> None:
        messages = body["messages"]
        if self.requests:
            before = self.requests[-1]["messages"]
            assert messages[: len(before)] == before, "the history was changed"
        known = {tool["name"] for tool in body.get("tools", [])}
        for earlier, later in pairwise(messages):
            called = [b["id"] for b in earlier["content"] if isinstance(b, dict) and b["type"] == "tool_use"]
            assert all(
                b["name"] in known for b in earlier["content"] if isinstance(b, dict) and b["type"] == "tool_use"
            )
            if called:
                given = [b["tool_use_id"] for b in later["content"] if b["type"] == "tool_result"]
                assert given == called, "every call needs its result"
        assert messages[-1]["role"] == "user"


def _decoded(block: Body) -> Body:
    text = block["content"]
    try:
        return {"error": block.get("is_error", False), "content": json.loads(text)}
    except ValueError:
        return {"error": block.get("is_error", False), "content": text}
