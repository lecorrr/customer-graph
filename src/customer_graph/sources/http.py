"""Calling the systems: sign-in, waiting when told to wait, and errors that say what failed."""

import random
import time
from collections.abc import Callable, Generator, Mapping
from typing import Any

import httpx2
from azure.core.credentials import TokenCredential

RETRY = frozenset({408, 429, 500, 502, 503, 504})
MAX_WAIT_SECONDS = 60.0


class SourceError(Exception):
    """A system refused a request or answered in a way the connector cannot use."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ClientCredentials(httpx2.Auth):
    """OAuth 2.0 client credentials. A refused token is replaced once, then the refusal stands."""

    requires_response_body = True

    def __init__(self, token_url: str, client_id: str, client_secret: str, scope: str | None = None) -> None:
        self._token_url = token_url
        self._form = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        }
        if scope:
            self._form["scope"] = scope
        self._token: str | None = None

    def auth_flow(self, request: httpx2.Request) -> Generator[httpx2.Request, httpx2.Response]:
        if self._token is None:
            self._token = self._read((yield self._token_request()))
        request.headers["Authorization"] = f"Bearer {self._token}"
        response = yield request
        if response.status_code == 401:
            self._token = self._read((yield self._token_request()))
            request.headers["Authorization"] = f"Bearer {self._token}"
            yield request

    def _token_request(self) -> httpx2.Request:
        return httpx2.Request("POST", self._token_url, data=self._form)

    def _read(self, response: httpx2.Response) -> str:
        if response.status_code != 200:
            raise SourceError(f"sign-in at {self._token_url} failed: {response.status_code}", response.status_code)
        token = response.json().get("access_token")
        if not isinstance(token, str):
            raise SourceError(f"sign-in at {self._token_url} returned no token")
        return token


class EntraCredential(httpx2.Auth):
    """A managed identity or any other credential of the Azure SDK, which renews its own tokens."""

    def __init__(self, credential: TokenCredential, scope: str) -> None:
        self._credential = credential
        self._scope = scope

    def auth_flow(self, request: httpx2.Request) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = f"Bearer {self._credential.get_token(self._scope).token}"
        yield request


class HeaderKey(httpx2.Auth):
    def __init__(self, header: str, key: str) -> None:
        self._header = header
        self._key = key

    def auth_flow(self, request: httpx2.Request) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers[self._header] = self._key
        yield request


class Api:
    """A client for one system. Busy or broken answers are tried again, everything else is an error."""

    def __init__(
        self, client: httpx2.Client, *, attempts: int = 6, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self._client = client
        self._attempts = attempts
        self.sleep = sleep

    def get(
        self, url: str, params: Mapping[str, str] | None = None, headers: Mapping[str, str] | None = None
    ) -> httpx2.Response:
        return self._send("GET", url, params=params, headers=headers)

    def get_json(
        self, url: str, params: Mapping[str, str] | None = None, headers: Mapping[str, str] | None = None
    ) -> Any:
        return self._json(self.get(url, params, headers))

    def post(self, url: str, body: Mapping[str, object]) -> httpx2.Response:
        return self._send("POST", url, json=dict(body))

    def post_json(self, url: str, body: Mapping[str, object]) -> Any:
        return self._json(self.post(url, body))

    def _send(self, method: str, url: str, **options: Any) -> httpx2.Response:
        reason = ""
        for attempt in range(1, self._attempts + 1):
            wait = min(MAX_WAIT_SECONDS, 2.0 ** (attempt - 1)) * random.uniform(0.5, 1.0)  # noqa: S311
            try:
                response = self._client.request(method, url, **options)
            except httpx2.TransportError as e:
                reason = f"{type(e).__name__}: {e}"
            except SourceError as e:
                # Raised by the sign-in, whose server can be busy like any other.
                if e.status not in RETRY:
                    raise
                reason = str(e)
            else:
                if response.status_code not in RETRY:
                    return self._checked(method, response)
                reason = f"status {response.status_code}"
                wait = _asked_wait(response) if "Retry-After" in response.headers else wait
            if attempt < self._attempts:
                self.sleep(wait)
        raise SourceError(f"{method} {_place(url)} failed {self._attempts} times, last with {reason}")

    def _checked(self, method: str, response: httpx2.Response) -> httpx2.Response:
        if response.is_error:
            text = " ".join(response.text.split())[:300]
            place = _place(str(response.request.url))
            raise SourceError(f"{method} {place}: {response.status_code} {text}", response.status_code)
        return response

    @staticmethod
    def _json(response: httpx2.Response) -> Any:
        try:
            return response.json()
        except ValueError as e:
            raise SourceError(f"{_place(str(response.request.url))} did not answer with JSON") from e


def _asked_wait(response: httpx2.Response) -> float:
    try:
        return min(MAX_WAIT_SECONDS, max(0.0, float(response.headers["Retry-After"])))
    except ValueError:
        return 5.0


def _place(url: str) -> str:
    """The address without its query, which can hold tokens."""
    return url.partition("?")[0]
