"""The connectors wired to a running set of simulators, as the application wires them."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import httpx2

from customer_graph.core.directory import AccessRules, Directory
from customer_graph.landing import Landing, LocalStore
from customer_graph.sources import (
    Api,
    Clari,
    ClientCredentials,
    Jira,
    MicrosoftGraph,
    Salesforce,
    ServiceNow,
    Source,
    collect,
)
from customer_graph.sources.http import HeaderKey
from customer_graph.sources.microsoft import read_directory
from larkmoor.apis.office import CLIENT_ID, CLIENT_SECRET, TENANT

SITES = ("Contracts", "Customer Success", "Releases", "Legal", "Revenue")


@contextmanager
def apis(url: str) -> Iterator[dict[str, Api]]:
    def signed_in(token_path: str, scope: str | None = None) -> ClientCredentials:
        return ClientCredentials(f"{url}{token_path}", CLIENT_ID, CLIENT_SECRET, scope)

    graph = signed_in(f"/graph/{TENANT}/oauth2/v2.0/token", "https://graph.microsoft.com/.default")
    auths: dict[str, httpx2.Auth] = {
        "salesforce": signed_in("/salesforce/services/oauth2/token"),
        "clari": HeaderKey("apikey", CLIENT_SECRET),
        "jira": httpx2.BasicAuth(CLIENT_ID, CLIENT_SECRET),
        "servicenow": signed_in("/servicenow/oauth_token.do"),
        "graph": graph,
    }
    bases = {name: f"{url}/{name}" + ("/v4" if name == "clari" else "") for name in auths}
    clients = {name: httpx2.Client(base_url=bases[name], auth=auth, timeout=30) for name, auth in auths.items()}
    try:
        yield {name: Api(client, sleep=lambda _: None) for name, client in clients.items()}
    finally:
        for client in clients.values():
            client.close()


def sources(
    apis: dict[str, Api], landing: Landing, rules: AccessRules, today: datetime
) -> tuple[Directory, list[Source]]:
    directory = read_directory(apis["graph"])
    return directory, [
        Salesforce(apis["salesforce"], directory, rules),
        Clari(apis["clari"], directory, rules, "renewals", today.date()),
        Jira(apis["jira"], directory, ["POL", "BIL", "CLM", "PRT", "ANL"]),
        ServiceNow(apis["servicenow"], directory, rules),
        MicrosoftGraph(apis["graph"], landing, directory, rules, SITES, "larkmoor.example"),
    ]


def ingest(url: str, root: Path, rules: AccessRules, now: datetime, only: str | None = None) -> Directory:
    """One run of the connectors, as of ``now``."""
    landing = Landing(LocalStore(root))
    with apis(url) as connected:
        directory, found = sources(connected, landing, rules, now)
        for source in found:
            if only is None or source.system == only:
                collect(source, landing, now)
    return directory
