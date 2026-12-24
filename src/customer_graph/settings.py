"""Every setting, read from ``CG_…`` variables or a ``.env`` file and checked before anything starts.

A group such as ``CG_JIRA__URL`` is optional as a whole: without it that system is left out."""

import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict, SettingsError

from customer_graph.core.validation import what_is_wrong
from customer_graph.models import ASSISTANT_MODEL, READER_MODEL, Provider

PREFIX = "CG_"


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OAuthApp(Part):
    url: str
    client_id: str
    client_secret: SecretStr
    # Where people open a record, if that is not where the API is.
    web_url: str | None = None


class ClariSettings(Part):
    url: str
    api_key: SecretStr
    forecast_id: str


class JiraSettings(Part):
    url: str
    email: str
    api_token: SecretStr
    projects: tuple[str, ...] = Field(min_length=1)
    web_url: str | None = None


class GraphApiSettings(Part):
    """Microsoft Graph. Without a client secret the process signs in with its own identity."""

    url: str = "https://graph.microsoft.com"
    token_url: str | None = None
    client_id: str | None = None
    client_secret: SecretStr | None = None
    sites: tuple[str, ...] = Field(min_length=1)


class Fabric(Part):
    """The Fabric workspace with the lakehouse and the two notebooks that run its steps. All are ids."""

    workspace: str
    lakehouse: str
    load_notebook: str
    publish_notebook: str
    # A regional address keeps the data inside the region of the capacity.
    onelake_host: str = "onelake.dfs.fabric.microsoft.com"
    api_url: str = "https://api.fabric.microsoft.com"


class ModelSettings(Part):
    provider: Provider = Provider.FOUNDRY
    resource: str | None = None
    api_key: SecretStr | None = None
    base_url: str | None = None
    assistant: str = ASSISTANT_MODEL
    reader: str = READER_MODEL

    @model_validator(mode="after")
    def _names_its_place(self) -> "ModelSettings":
        if self.provider is Provider.FOUNDRY and not self.resource:
            raise ValueError("Foundry needs the name of the resource")
        if self.provider is Provider.ANTHROPIC and not self.api_key:
            raise ValueError("the Anthropic API needs a key")
        return self


class SignIn(Part):
    """Whose tokens the API accepts. The issuer publishes its other addresses and its keys itself."""

    issuer: str
    # The application id of the API, and the permission a token for it must carry, written out in full:
    # api://<application id>/Customers.Read
    audience: str
    scope: str
    # The application id under which the web page signs people in.
    page_client_id: str


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # An empty variable counts as one that is not there, which is how compose hands on what nobody set.
        env_prefix=PREFIX,
        env_nested_delimiter="__",
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        frozen=True,
        # Pydantic would print them, and the value beside a missing one can be a password.
        hide_input_in_errors=True,
    )

    # Files and tables live in this folder, or in Fabric if that is set.
    data_dir: Path = Path("var")
    fabric: Fabric | None = None
    # The moment everything is worked out for. Only a demonstration or an evaluation fixes it.
    as_of: AwareDatetime | None = None

    own_domain: str
    access_rules: Path = Path("config/access.json")
    # The parts of SharePoint: folders named after customers, signed contracts, notes of meetings.
    customer_sites: tuple[str, ...] = Field(min_length=1)
    contract_sites: tuple[str, ...] = Field(min_length=1)
    notes_sites: tuple[str, ...] = ()

    salesforce: OAuthApp | None = None
    clari: ClariSettings | None = None
    jira: JiraSettings | None = None
    servicenow: OAuthApp | None = None
    graph: GraphApiSettings | None = None

    ocr: Literal["tesseract", "azure"] = "tesseract"
    ocr_languages: str = "eng"
    document_intelligence_url: str | None = None
    # "rules" needs no model and understands little more than the invented company's templates.
    finder: Literal["rules", "model"] = "rules"
    model: ModelSettings | None = None

    embedding_model: Path = Path("var/models/all-MiniLM-L6-v2")
    falkordb_url: str = "redis://127.0.0.1:6379"
    falkordb_password: SecretStr | None = None
    # Of the user "reader", who can do nothing but read. The API and the assistant sign in with it.
    falkordb_reader_password: SecretStr | None = None

    sign_in: SignIn | None = None
    public_url: str = "http://127.0.0.1:8000"
    questions_per_hour: int = Field(default=60, ge=1)
    log_format: Literal["text", "json"] = "text"

    @model_validator(mode="after")
    def _is_complete(self) -> "Settings":
        if self.finder == "model" and self.model is None:
            raise ValueError("CG_FINDER=model needs the CG_MODEL__… settings")
        if self.ocr == "azure" and not self.document_intelligence_url:
            raise ValueError("CG_OCR=azure needs CG_DOCUMENT_INTELLIGENCE_URL")
        return self

    def now(self) -> datetime:
        return self.as_of or datetime.now(UTC)


class SettingsRefused(ValueError):
    """Names and reasons, without any value."""


def load_settings(env_file: Path = Path(".env")) -> Settings:
    names = {name.upper() for name in os.environ} | {name.upper() for name in _names_in(env_file)}
    unknown = sorted(n for n in names if n.startswith(PREFIX) and not _is_known(n.removeprefix(PREFIX).lower()))
    if unknown:
        # They start like one of ours and are none. Most likely they are misspelt.
        raise SettingsRefused(f"unknown settings: {', '.join(unknown)}")
    try:
        return Settings(_env_file=env_file)
    except SettingsError as e:
        raise SettingsRefused(str(e)) from None
    except ValidationError as e:
        hint = "" if env_file.is_file() else f" (there is no {env_file} here; .env.example is one for the demo)"
        raise SettingsRefused(f"{what_is_wrong(e, _variable)}{hint}") from None


def _variable(place: str) -> str:
    return f"{PREFIX}{place.replace('.', '__').upper()}"


def _names_in(env_file: Path) -> list[str]:
    lines = env_file.read_text().splitlines() if env_file.is_file() else []
    return [line.partition("=")[0].strip() for line in lines if "=" in line and not line.lstrip().startswith("#")]


def _is_known(name: str) -> bool:
    """Whether a group exists. What is wrong inside a group is reported by the group itself."""
    fields: Mapping[str, object] = Settings.model_fields
    return name.partition("__")[0] in fields
