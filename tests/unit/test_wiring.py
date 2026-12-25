import pytest

from customer_graph import wiring
from customer_graph.documents import DocumentIntelligence, Tesseract
from customer_graph.landing import LocalStore, OneLakeStore
from customer_graph.pipeline import FabricLakehouse, LocalLakehouse
from customer_graph.reading import ModelFinder, RuleFinder
from customer_graph.wiring import SettingMissing
from tests.unit.test_settings import settings_with

IN_FABRIC = [
    "CG_FABRIC__WORKSPACE=ws", "CG_FABRIC__LAKEHOUSE=lh",
    "CG_FABRIC__LOAD_NOTEBOOK=n1", "CG_FABRIC__PUBLISH_NOTEBOOK=n2",
]  # fmt: skip


def test_on_this_machine_files_and_tables_are_folders(tmp_path):
    settings = settings_with(tmp_path, f"CG_DATA_DIR={tmp_path}")
    assert isinstance(wiring.file_store(settings), LocalStore)
    assert wiring.tables(settings).root == f"{tmp_path}/tables"
    with wiring.lakehouse(settings) as lakehouse:
        assert isinstance(lakehouse, LocalLakehouse)


def test_in_fabric_they_are_in_onelake_of_the_chosen_region(tmp_path):
    settings = settings_with(
        tmp_path, *IN_FABRIC, "CG_FABRIC__ONELAKE_HOST=westeurope-onelake.dfs.fabric.microsoft.com"
    )
    assert isinstance(wiring.file_store(settings), OneLakeStore)
    assert wiring.tables(settings).root == "abfss://ws@westeurope-onelake.dfs.fabric.microsoft.com/lh/Tables"
    with wiring.lakehouse(settings) as lakehouse:
        assert isinstance(lakehouse, FabricLakehouse)


def test_the_chosen_ocr_and_finder_are_used(tmp_path):
    settings = settings_with(tmp_path)
    reader = wiring.document_reader(settings, LocalStore(tmp_path))
    assert (type(reader._ocr), type(reader._finder)) == (Tesseract, RuleFinder)
    settings = settings_with(
        tmp_path, "CG_OCR=azure", "CG_DOCUMENT_INTELLIGENCE_URL=https://ocr.example", "CG_FINDER=model",
        "CG_MODEL__RESOURCE=customers", "CG_MODEL__API_KEY=k",
    )  # fmt: skip
    reader = wiring.document_reader(settings, LocalStore(tmp_path))
    assert (type(reader._ocr), type(reader._finder)) == (DocumentIntelligence, ModelFinder)


def test_without_a_way_to_sign_in_nothing_is_served(tmp_path):
    settings = settings_with(tmp_path).model_copy(update={"sign_in": None})
    with pytest.raises(SettingMissing, match="nobody could be told apart"):
        wiring.services(settings, tmp_path / "questions")


def test_without_the_directory_nothing_is_fetched(tmp_path):
    settings = settings_with(tmp_path).model_copy(update={"graph": None})
    with pytest.raises(SettingMissing, match="people and groups come from"), wiring.Sources(settings, None, None):
        pass
