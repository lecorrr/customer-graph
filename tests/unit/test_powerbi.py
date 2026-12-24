"""The Power BI model and its report. Whether the tables have these columns is tested with the lakehouse."""

import re

import pytest

from tests.powerbi import model_tables, plain, row_filters, shown_fields

TABLES = model_tables()
# Days and the time of the publication are no secret.
FOR_EVERYBODY = {"Calendar", "Publication"}


def test_every_row_of_every_table_is_filtered_by_reader():
    who = "'Access people'[Sign-in name] = LOWER(USERPRINCIPALNAME())"
    theirs = f"SELECTCOLUMNS(FILTER('Access people', {who}), \"id\", 'Access people'[Access id])"
    expected = {name: f"{name!r}[Access id] IN {theirs}" for name in TABLES.keys() - FOR_EVERYBODY - {"Access people"}}
    found = {name: re.sub(rf"^{name}\b", f"'{name}'", rule) for name, rule in row_filters().items()}
    assert found == expected | {"Access people": who}
    assert all("Access id" in TABLES[name].columns for name in expected)


def test_the_report_shows_only_what_the_model_has():
    fields = list(shown_fields())
    assert len(fields) > 30
    for visual, kind, table, name in fields:
        assert name in (TABLES[table].measures if kind == "Measure" else TABLES[table].columns), (visual, table, name)


@pytest.mark.parametrize(
    ("measure", "formula"), [(name, text) for table in TABLES.values() for name, text in table.measures.items()]
)
def test_a_formula_names_columns_and_measures_that_exist(measure, formula):
    known = {(table, column) for table, found in TABLES.items() for column in found.columns}
    measures = {name for table in TABLES.values() for name in table.measures}
    named = re.findall(r"('[^']+'|\b\w+)?\[([^\]]+)\]", formula)
    assert named or "COUNTROWS(" in formula, measure
    for table, name in named:
        assert (plain(table), name) in known if table else name in measures, (table, name)
