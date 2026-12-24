"""What every answer gets: headers that keep a browser from doing more than the page needs, and a
line in the log."""

import logging
import time
from collections.abc import Callable

from opentelemetry import trace
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("customer_graph.requests")
tracer = trace.get_tracer(__name__)
QUIET = {"/healthz", "/readyz"}


class Envelope:
    def __init__(self, app: ASGIApp, headers: Callable[[], dict[str, str]]) -> None:
        self._app = app
        self._headers = headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started, status = time.monotonic(), 500

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                extra = [(name.lower().encode(), value.encode()) for name, value in self._headers().items()]
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        with tracer.start_as_current_span("request") as span:
            try:
                await self._app(scope, receive, send_with_headers)
            finally:
                # The path as it was declared, so that no id of a customer gets into the log.
                route = getattr(scope.get("route"), "path", scope["path"] if status != 404 else "?")
                span.set_attributes({"http.route": route, "http.response.status_code": status})
                if route not in QUIET:
                    seconds = round(time.monotonic() - started, 3)
                    log.info("%s %s %s", scope["method"], route, status, extra={"status": status, "seconds": seconds})


def browser_headers(token_endpoint: str, is_https: bool) -> dict[str, str]:
    origin = "/".join(token_endpoint.split("/")[:3])
    headers = {
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        f"connect-src 'self' {origin}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    return headers | ({"Strict-Transport-Security": "max-age=31536000"} if is_https else {})
