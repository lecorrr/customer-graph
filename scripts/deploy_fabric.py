"""Puts the items of ``fabric/`` into a workspace and prints the ids that the Azure templates ask for.

    python scripts/deploy_fabric.py <id of the workspace> [--connection <id of the connection>]

The connection is the way of the Power BI model into the lakehouse, with a fixed identity. Before
there is one, the model is deployed without it and shows nobody anything."""

import argparse
import tempfile
from pathlib import Path

import yaml
from azure.core.credentials import TokenCredential
from azure.identity import AzureCliCredential
from fabric_cicd import FabricWorkspace, append_feature_flag, publish_all_items

ITEMS = Path(__file__).resolve().parents[1] / "fabric"
MODEL = "Customers"
KINDS = ["Lakehouse", "Environment", "Notebook", "SemanticModel", "Report"]
# What the refresh job has to know, by the name of the variable in infra/main.bicepparam.
WANTED = {
    "FABRIC_LAKEHOUSE_ID": ("Lakehouse", "customer_lake"),
    "FABRIC_LOAD_NOTEBOOK_ID": ("Notebook", "load"),
    "FABRIC_PUBLISH_NOTEBOOK_ID": ("Notebook", "publish"),
}


class NotReady(Exception):
    """Something has to exist before the items can be deployed."""


def deploy(workspace_id: str, credential: TokenCredential, connection: str | None) -> dict[str, str]:
    if not list(ITEMS.glob("customer_lakehouse.Environment/Libraries/CustomLibraries/*.whl")):
        raise NotReady("the wheel is missing: make fabric-wheel")
    # Otherwise a model that lost its way into the lakehouse would count as deployed.
    append_feature_flag("enable_strict_semantic_model_binding")
    with tempfile.TemporaryDirectory() as folder:
        parameters = Path(folder, "parameter.yml")
        parameters.write_text(yaml.safe_dump(with_connection(connection)))
        workspace = FabricWorkspace(
            workspace_id=workspace_id, repository_directory=str(ITEMS), item_type_in_scope=KINDS,
            token_credential=credential, parameter_file_path=str(parameters),
        )  # fmt: skip
        publish_all_items(workspace)
        workspace._refresh_deployed_items()  # the library has no public way to ask
    return {name: workspace.deployed_items[kind][title].guid for name, (kind, title) in WANTED.items()}


def with_connection(connection: str | None) -> dict[str, object]:
    parameters: dict[str, object] = yaml.safe_load((ITEMS / "parameter.yml").read_text())
    if connection:
        models = [{"semantic_model_name": MODEL, "connection_id": {"_ALL_": connection}}]
        parameters["semantic_model_binding"] = {"models": models}
    return parameters


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workspace")
    parser.add_argument("--connection")
    chosen = parser.parse_args()
    for name, value in deploy(chosen.workspace, AzureCliCredential(), chosen.connection or None).items():
        print(f"{name}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
