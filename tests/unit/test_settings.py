from pathlib import Path
from traceback import format_exception

import pytest

from customer_graph.core.ontology import BASED_ON_ENDS, EDGES, NODES, as_text
from customer_graph.settings import SettingsRefused, load_settings
from customer_lakehouse.gold import graph_tables

EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


def settings_with(tmp_path: Path, *lines: str):
    file = tmp_path / ".env"
    file.write_text("\n".join([EXAMPLE.read_text(), *lines]))
    return load_settings(file)


def test_the_example_is_complete(tmp_path):
    settings = settings_with(tmp_path)
    assert settings.jira.projects == ("POL", "BIL", "CLM", "PRT", "ANL")
    assert settings.model is None
    assert "larkmoor-secret" not in repr(settings), "secrets do not show in a log"


def test_the_demo_has_the_same_settings_with_its_own_addresses():
    """Two files say nearly the same, because compose cannot replace a part of a value. The passwords
    of the graph are not among them: each service gets only its own, from compose.yaml."""
    example = [line for line in EXAMPLE.read_text().splitlines() if line.startswith("CG_") and "PASSWORD" not in line]
    demo = (EXAMPLE.parent / "docker" / "demo.env").read_text()
    for inside, outside in (
        ("larkmoor.localhost:8900", "127.0.0.1:8900"),
        ("redis://graph:6379", "redis://127.0.0.1:16379"),
    ):
        demo = demo.replace(inside, outside)
    assert [line for line in demo.splitlines() if not line.startswith("#")] == example


def test_an_empty_variable_is_none(tmp_path):
    assert settings_with(tmp_path, "CG_MODEL__PROVIDER=", "CG_MODEL__API_KEY=").model is None


def test_a_misspelt_name_is_an_error(tmp_path):
    with pytest.raises(SettingsRefused, match="CG_QUESTIONS_PER_HUOR"):
        settings_with(tmp_path, "CG_QUESTIONS_PER_HUOR=5")


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        (["CG_JIRA__URI=http://x"], "CG_JIRA__URI: Extra inputs are not permitted"),
        (["CG_CUSTOMER_SITES=Contracts"], "customer_sites"),
        (["CG_AS_OF=2026-12-14T06:00:00"], "timezone"),
        (["CG_FINDER=model"], "needs the CG_MODEL__"),
        (["CG_OCR=azure"], "needs CG_DOCUMENT_INTELLIGENCE_URL"),
        (["CG_MODEL__PROVIDER=foundry"], "Foundry needs the name of the resource"),
        (["CG_MODEL__PROVIDER=anthropic"], "the Anthropic API needs a key"),
        (["CG_QUESTIONS_PER_HOUR=0"], "greater than or equal to 1"),
    ],
)
def test_settings_that_do_not_fit_together_are_refused(tmp_path, lines, reason):
    with pytest.raises(SettingsRefused, match=reason):
        settings_with(tmp_path, *lines)


def test_a_missing_setting_is_named_and_no_other_one_is_shown(tmp_path):
    """The message ends in a log, and what stands beside the missing one can be a password."""
    file = tmp_path / ".env"
    file.write_text("CG_JIRA__URL=http://x\nCG_JIRA__API_TOKEN=very-secret\nCG_FALKORDB_PASSWORD=also-secret")
    with pytest.raises(SettingsRefused) as refused:
        load_settings(file)
    told = "".join(format_exception(refused.value))
    assert "CG_OWN_DOMAIN: Field required" in told
    assert "CG_JIRA__EMAIL: Field required" in told
    assert "secret" not in told
    with pytest.raises(SettingsRefused, match=r"there is no .* here"):
        load_settings(tmp_path / "nowhere")


def test_the_ontology_is_what_the_lakehouse_builds():
    built = {label: tuple(columns.split(", ")) for label, (_, _, columns) in graph_tables.NODES.items()}
    described = {label: tuple(p for p in node.properties if p != "id") for label, node in NODES.items()}
    assert {label: set(names) for label, names in described.items()} == {k: set(v) for k, v in built.items()}


def test_every_edge_the_lakehouse_builds_is_described():
    built = {(kind, start, end) for kind, start, end, _ in graph_tables.EDGES}
    described = {(kind, edge.start, edge.end) for kind, edge in EDGES.items()}
    described |= {("BASED_ON", "RiskSignal", end) for end in BASED_ON_ENDS}
    assert built == described


def test_the_text_for_the_model_names_everything():
    text = as_text()
    assert all(name in text for name in [*NODES, *EDGES, "BASED_ON"])
