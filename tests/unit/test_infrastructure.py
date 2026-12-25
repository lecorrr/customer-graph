"""What the templates and the code must agree on. Bicep checks the rest when it compiles them."""

import re
import tomllib
from pathlib import Path

import pytest
import yaml

from customer_graph import wiring
from customer_graph.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
APPS = (ROOT / "infra/modules/apps.bicep").read_text()
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text())
FABRIC = ROOT / "fabric/customer_lakehouse.Environment/Libraries/PublicLibraries/environment.yml"


def given(start: str, end: str) -> dict[str, str]:
    """The settings in this part of the template, each with a value of the kind it will have."""
    part = APPS[APPS.index(start) :]
    part = part[: part.index(end)]
    found = dict(re.findall(r"\{ name: '(CG_\w+)', value: (.+?) \}\n", part))
    found |= dict.fromkeys(re.findall(r"(?:setting|name): '(CG_\w+)', secret", part), "secret")
    return {name: sample(expression) for name, expression in found.items()}


def sample(expression: str) -> str:
    if expression == "string(settings.questionsPerHour)":
        return "60"
    if expression.startswith("string("):
        return '["one"]'
    literal = re.fullmatch(r"'([^$]*)'", expression)
    return literal[1] if literal else "https://somewhere.example"


SHARED = given("var sharedSettings", "\n]")
CONTAINERS = {
    "api": SHARED | given("resource api ", "probes:"),
    "refresh": SHARED | given("var sourceSecrets", "\n]") | given("resource refresh ", "output url"),
}


@pytest.mark.parametrize("container", CONTAINERS)
def test_a_container_gets_settings_it_can_start_with(container, monkeypatch, tmp_path):
    for name, value in CONTAINERS[container].items():
        monkeypatch.setenv(name, value)
    settings = load_settings(tmp_path / "none")
    assert settings.model.provider == "foundry"
    if container == "api":
        assert settings.sign_in is not None
        assert settings.falkordb_reader_password is not None
        assert settings.falkordb_password is None, "the API must not be able to write"
        assert settings.salesforce is None, "the API has no business with the source systems"
    else:
        assert settings.fabric is not None
        assert (settings.finder, settings.ocr) == ("model", "azure")
        assert None not in (settings.salesforce, settings.clari, settings.jira, settings.servicenow, settings.graph)


def test_the_database_lets_as_many_queries_wait_as_its_readers_can_send():
    [waiting] = re.findall(r"MAX_QUEUED_QUERIES (\d+)", (ROOT / "docker/graph/start.sh").read_text())
    command = COMPOSE["services"]["api"]["command"]
    in_the_demo = int(command[command.index("--processes") + 1])
    replicas = int(re.findall(r"maxReplicas: (\d+)", APPS[APPS.index("resource api ") :])[0])
    # While a new version starts in Azure, the one before still answers.
    in_azure = 2 * replicas
    assert wiring.READER_CONNECTIONS * max(in_the_demo, in_azure) <= int(waiting)


def test_no_key_and_no_password_is_written_down():
    assert not re.findall(r"listKeys|adminUserEnabled: true|disableLocalAuth: false", "".join(
        file.read_text() for file in (ROOT / "infra").rglob("*.bicep")
    ))  # fmt: skip


def test_fabric_installs_the_versions_the_lakehouse_was_tested_with():
    locked = {one["name"]: one["version"] for one in tomllib.loads((ROOT / "uv.lock").read_text())["package"]}
    needs = tomllib.loads((ROOT / "lakehouse/pyproject.toml").read_text())["project"]["dependencies"]
    names = [re.split(r"[^\w-]", need)[0] for need in needs]
    assert yaml.safe_load(FABRIC.read_text()) == {
        "dependencies": [{"pip": [f"{name}=={locked[name]}" for name in names]}]
    }, f"raise the versions in {FABRIC.relative_to(ROOT)} together with uv.lock"
