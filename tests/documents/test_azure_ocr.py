"""The adapter for Azure Document Intelligence, through Microsoft's own client, against an answer in
the shape its REST reference describes. It has never met the real service."""

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.core.credentials import AzureKeyCredential

from customer_graph.documents import DocumentIntelligence

TEXT = "Contract C-1041 notice"


def word(content: str, confidence: float) -> dict:
    return {
        "content": content, "confidence": confidence, "span": {"offset": TEXT.index(content), "length": len(content)},
        "polygon": [1, 1, 2, 1, 2, 1.25, 1, 1.25],
    }  # fmt: skip


RESULT = {
    "status": "succeeded",
    "analyzeResult": {
        "apiVersion": "2024-11-30", "modelId": "prebuilt-layout", "stringIndexType": "unicodeCodePoint",
        "content": TEXT,
        "pages": [
            {
                "pageNumber": 2, "width": 8.27, "height": 11.69, "unit": "inch",
                "words": [word("Contract", 0.99), word("C-1041", 0.81), word("notice", 0.4)],
                "lines": [
                    {
                        "content": "Contract C-1041", "polygon": [1, 1, 3, 1, 3, 1.25, 1, 1.25],
                        "spans": [{"offset": 0, "length": 15}],
                    },
                    {"content": "notice", "spans": [{"offset": 16, "length": 6}]},
                ],
            },
            {"pageNumber": 3, "width": 8.27, "height": 11.69, "unit": "inch"},
        ],
    },
}  # fmt: skip


@pytest.fixture
def service() -> Iterator[tuple[str, list[str]]]:
    asked: list[str] = []

    class Service(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append(f"{self.path} {sent}")
            self.send_response(202)
            address = f"http://127.0.0.1:{self.server.server_port}/documentintelligence/results/1"
            self.send_header("Operation-Location", address)
            self.send_header("Retry-After", "0")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            body = json.dumps(RESULT).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Service) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}", asked
        server.shutdown()


def test_lines_come_with_their_height_and_the_confidence_of_their_words(service):
    url, asked = service
    with DocumentIntelligenceClient(url, AzureKeyCredential("k")) as client:
        pages = DocumentIntelligence(client).read(b"%PDF", [2, 3])
    (request,) = asked
    assert "prebuilt-layout:analyze" in request
    assert "pages=2%2C3" in request or "pages=2,3" in request
    assert "'base64Source': 'JVBERg=='" in request
    first, second = pages[2]
    assert (first.text, first.confidence, first.size) == ("Contract C-1041", 0.9, 18.0)
    assert (second.text, second.confidence, second.size) == ("notice", 0.4, 0.0)
    assert pages[3] == [], "an empty page is a page without lines, not a missing one"
