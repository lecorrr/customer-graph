"""Builds the parts from the settings. Only the entry points use it."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import httpx2
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.identity import DefaultAzureCredential
from falkordb import FalkorDB
from redis import BlockingConnectionPool

from customer_graph.api import Allowance, Doorkeeper, IdentityProvider, Services
from customer_graph.assistant import Assistant, Links
from customer_graph.core.directory import AccessRules, Directory
from customer_graph.documents import DocumentIntelligence, Ocr, Tesseract
from customer_graph.graph import Graphs, MiniLm
from customer_graph.landing import FileStore, Landing, LocalStore, OneLakeStore
from customer_graph.models import ModelAccess, async_client, client
from customer_graph.pipeline.lakehouse import FabricLakehouse, Lakehouse, LocalLakehouse
from customer_graph.reading import DocumentReader, Finder, ModelFinder, RuleFinder, Sites
from customer_graph.settings import GraphApiSettings, JiraSettings, ModelSettings, OAuthApp, Settings
from customer_graph.sources import Api, Clari, ClientCredentials, Jira, MicrosoftGraph, Salesforce, ServiceNow, Source
from customer_graph.sources.http import EntraCredential, HeaderKey
from customer_graph.sources.microsoft import read_directory
from customer_graph.tables import Tables

GRAPH_SCOPE = "https://graph.microsoft.com/.default"
FABRIC_SCOPE = "https://api.fabric.microsoft.com/.default"
STORAGE_SCOPE = "https://storage.azure.com/.default"
TIMEOUT_SECONDS = 60
SIGN_IN_TIMEOUT_SECONDS = 10
# Of each process that reads the graph. When more than 25 queries wait (docker/graph/start.sh), the
# database refuses the next one. With so few connections they wait here instead, and none is refused.
READER_CONNECTIONS = 6
READER_WAIT_SECONDS = 10


class SettingMissing(ValueError):
    """A command needs a setting that has no default."""


def file_store(settings: Settings) -> FileStore:
    fabric = settings.fabric
    if fabric is None:
        return LocalStore(settings.data_dir / "files")
    address = f"https://{fabric.onelake_host}"
    return OneLakeStore(address, fabric.workspace, f"{fabric.lakehouse}/Files", DefaultAzureCredential())


def tables(settings: Settings) -> Tables:
    fabric = settings.fabric
    if fabric is None:
        return Tables(str(settings.data_dir / "tables"))
    credential = DefaultAzureCredential()

    def options() -> Mapping[str, str]:
        return {"bearer_token": credential.get_token(STORAGE_SCOPE).token, "use_fabric_endpoint": "true"}

    return Tables(f"abfss://{fabric.workspace}@{fabric.onelake_host}/{fabric.lakehouse}/Tables", options)


@contextmanager
def lakehouse(settings: Settings) -> Iterator[Lakehouse]:
    fabric = settings.fabric
    if fabric is None:
        yield LocalLakehouse(settings.data_dir, settings.own_domain, settings.customer_sites)
        return
    auth = EntraCredential(DefaultAzureCredential(), FABRIC_SCOPE)
    with httpx2.Client(base_url=fabric.api_url, auth=auth, timeout=TIMEOUT_SECONDS) as connection:
        yield FabricLakehouse(Api(connection), fabric, settings.own_domain, settings.customer_sites)


def graph_database(settings: Settings) -> FalkorDB:
    """The graph, for those who publish it."""
    password = settings.falkordb_password
    return FalkorDB.from_url(settings.falkordb_url, password=password.get_secret_value() if password else None)


def graph_reader(settings: Settings) -> FalkorDB:
    """The graph for the API and the assistant. Without a password, as on a developer's machine,
    the database has no users that could be told apart."""
    password = settings.falkordb_reader_password
    user = {"username": "reader", "password": password.get_secret_value()} if password else {}
    connections = BlockingConnectionPool.from_url(
        settings.falkordb_url,
        max_connections=READER_CONNECTIONS,
        timeout=READER_WAIT_SECONDS,
        decode_responses=True,
        **user,
    )
    return FalkorDB(connection_pool=connections)


def access_rules(settings: Settings) -> AccessRules:
    return AccessRules.model_validate_json(settings.access_rules.read_text())


class Sources:
    """The connectors that are configured. The directory comes first, because without it nobody
    could be given access to anything."""

    def __init__(self, settings: Settings, landing: Landing, now: datetime) -> None:
        self._settings = settings
        self._landing = landing
        self._now = now
        self._clients: list[httpx2.Client] = []

    def __enter__(self) -> tuple[Directory, list[Source]]:
        settings, rules = self._settings, access_rules(self._settings)
        if settings.graph is None:
            raise SettingMissing("CG_GRAPH__… is needed: people and groups come from Microsoft Entra ID")
        graph = self._api(settings.graph.url, _graph_sign_in(settings.graph))
        directory = read_directory(graph)
        return directory, [
            *self._business_systems(directory, rules),
            MicrosoftGraph(graph, self._landing, directory, rules, settings.graph.sites, settings.own_domain),
        ]

    def __exit__(self, *_: object) -> None:
        for connection in self._clients:
            connection.close()

    def _business_systems(self, directory: Directory, rules: AccessRules) -> Iterator[Source]:
        settings = self._settings
        if app := settings.salesforce:
            yield Salesforce(self._api(app.url, _oauth(app, "/services/oauth2/token")), directory, rules)
        if app := settings.servicenow:
            yield ServiceNow(self._api(app.url, _oauth(app, "/oauth_token.do")), directory, rules)
        if jira := settings.jira:
            basic = httpx2.BasicAuth(jira.email, jira.api_token.get_secret_value())
            yield Jira(self._api(jira.url, basic), directory, jira.projects)
        if clari := settings.clari:
            key = HeaderKey("apikey", clari.api_key.get_secret_value())
            yield Clari(self._api(clari.url, key), directory, rules, clari.forecast_id, self._now.date())

    def _api(self, url: str, auth: httpx2.Auth) -> Api:
        connection = httpx2.Client(base_url=url, auth=auth, timeout=TIMEOUT_SECONDS)
        self._clients.append(connection)
        return Api(connection)


def _oauth(app: OAuthApp, token_path: str) -> ClientCredentials:
    return ClientCredentials(f"{app.url.rstrip('/')}{token_path}", app.client_id, app.client_secret.get_secret_value())


def _graph_sign_in(graph: GraphApiSettings) -> httpx2.Auth:
    if graph.client_secret is None or graph.client_id is None or graph.token_url is None:
        return EntraCredential(DefaultAzureCredential(), GRAPH_SCOPE)
    return ClientCredentials(graph.token_url, graph.client_id, graph.client_secret.get_secret_value(), GRAPH_SCOPE)


def services(settings: Settings, questions: Path) -> Services:
    """Everything the API needs. In the file ``questions``, all processes of a server count together."""
    sign_in = settings.sign_in
    if sign_in is None:
        raise SettingMissing("CG_SIGN_IN__… is needed: without it nobody could be told apart")
    provider = IdentityProvider(httpx2.AsyncClient(timeout=SIGN_IN_TIMEOUT_SECONDS), sign_in.issuer)
    links = Links(_web(settings.salesforce), _web(settings.jira), _web(settings.servicenow))
    model = settings.model
    return Services(
        graphs=Graphs(graph_reader(settings), MiniLm(settings.embedding_model)),
        doorkeeper=Doorkeeper(provider, sign_in.issuer, sign_in.audience, sign_in.scope),
        links=links,
        allowance=Allowance(settings.questions_per_hour, questions),
        assistant=Assistant(async_client(model_access(model)), model.assistant, links) if model else None,
        page_client_id=sign_in.page_client_id,
        public_url=settings.public_url.rstrip("/"),
    )


def _web(system: OAuthApp | JiraSettings | None) -> str | None:
    return (system.web_url or system.url).rstrip("/") if system else None


def model_access(model: ModelSettings) -> ModelAccess:
    key = model.api_key.get_secret_value() if model.api_key else None
    return ModelAccess(model.provider, model.resource, key, model.base_url)


def document_reader(settings: Settings, store: FileStore) -> DocumentReader:
    return DocumentReader(store, _ocr(settings), _finder(settings))


def _ocr(settings: Settings) -> Ocr:
    if settings.ocr == "azure":
        assert settings.document_intelligence_url is not None  # the settings check this
        return DocumentIntelligence(
            DocumentIntelligenceClient(settings.document_intelligence_url, DefaultAzureCredential())
        )
    return Tesseract(settings.ocr_languages)


def _finder(settings: Settings) -> Finder:
    if settings.finder == "model":
        assert settings.model is not None  # the settings check this
        return ModelFinder(client(model_access(settings.model)), settings.model.reader)
    return RuleFinder()


def reading_sites(settings: Settings) -> Sites:
    return Sites(frozenset(settings.contract_sites), frozenset(settings.notes_sites))
