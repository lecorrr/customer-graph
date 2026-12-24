"""Records arrive in batches, in any order and more than once. The tables must not notice."""

from pathlib import Path

import pytest

from customer_lakehouse.bronze import BatchDamaged, load_bronze
from customer_lakehouse.cli import load
from customer_lakehouse.silver import FormatChanged, SuspiciousDeletion, rebuild_silver

pytestmark = pytest.mark.spark


def release(name: str = "2027.1", date: str | None = "2027-02-01") -> dict:
    return {"project": "POL", "name": name, "released": False, "releaseDate": date}


def releases(lake, columns: str = "key, name, release_date, deleted") -> list[tuple]:
    rows = lake.read("silver", "releases").selectExpr(*columns.split(", ")).orderBy("key").collect()
    return [tuple(str(value) for value in row) for row in rows]


def test_batches_are_loaded_once_and_only_when_they_are_finished(lake, land):
    assert load_bronze(lake) == 0, "an empty lake is no error"
    land("20261201T000000Z", ("release", "1", 1, release()))
    unfinished = Path(lake.files, "batches/jira/20261202T000000Z")
    unfinished.mkdir()
    (unfinished / "part.jsonl").write_text("{}\n")
    assert load_bronze(lake) == 1
    assert load_bronze(lake) == 0
    land("20261203T000000Z", ("release", "2", 3, release()), ("release", "3", 3, release()))
    assert load_bronze(lake) == 2


@pytest.mark.parametrize("problem", [{"promised": 2}, {"broken": "{not json"}])
def test_a_damaged_batch_stops_the_load_and_adds_nothing(lake, land, problem):
    rows = [("release", "1", 1, release()), *([problem["broken"]] if "broken" in problem else [])]
    land("20261201T000000Z", *rows, promised=problem.get("promised"))
    with pytest.raises(BatchDamaged, match="1 landed files differ from their manifest"):
        load_bronze(lake)
    assert not lake.exists("bronze", "records")


def test_the_newest_version_wins_whatever_the_order(lake, land):
    land("20261203T000000Z", ("release", "1", 3, release("new")), ("release", "1", 2, release("old")))
    load(lake)
    land("20261204T000000Z", ("release", "1", 1, release("older")), ("release", "2", 4, release("second")))
    load(lake)
    assert releases(lake, "key, name") == [("1", "new"), ("2", "second")]


def test_a_deleted_record_keeps_its_last_content_and_can_come_back(lake, land):
    land("20261201T000000Z", ("release", "1", 1, release("first")), ("release", "2", 1, release("other")))
    load(lake)
    land("20261202T000000Z", ("release", "1", 2, None))
    load(lake)
    assert releases(lake, "key, name, deleted") == [("1", "first", "True"), ("2", "other", "False")]
    land("20261203T000000Z", ("release", "1", 3, release("back")))
    load(lake)
    assert releases(lake, "key, name, deleted")[0] == ("1", "back", "False")


def test_content_and_deletion_in_one_load_are_the_same_as_in_two(lake, land):
    land("20261201T000000Z", ("release", "1", 1, release("first")), ("release", "2", 1, release("other")))
    load(lake)
    land("20261202T000000Z", ("release", "1", 2, release("second")), ("release", "3", 2, release("short")))
    land("20261203T000000Z", ("release", "1", 3, None), ("release", "3", 3, None), ("release", "4", 3, None))
    load(lake)
    assert releases(lake, "key, name, deleted") == [
        ("1", "second", "True"), ("2", "other", "False"), ("3", "short", "True"), ("4", "None", "True"),
    ]  # fmt: skip


def test_an_unreadable_record_is_set_aside_and_the_good_version_stays(lake, land):
    land("20261201T000000Z", ("release", "1", 1, release("good")))
    load(lake)
    land("20261202T000000Z", ("release", "1", 2, {"project": "POL", "released": False}))
    load(lake)
    assert releases(lake, "key, name") == [("1", "good")]
    held = lake.read("silver", "quarantined").first()
    assert (held.entity, held.key, held.reason) == ("release", "1", "missing or unreadable: name")


def test_many_unreadable_records_mean_that_the_format_changed(lake, land):
    land("20261201T000000Z", *[("release", str(n), 1, {"project": "POL", "released": False}) for n in range(6)])
    with pytest.raises(Exception, match=r"6 of 6 new jira release records cannot be read; missing: name") as failure:
        load(lake)
    assert FormatChanged.__name__ in str(failure.value)


def listing(*keys: str) -> dict:
    return {"keys": list(keys)}


def test_what_a_system_no_longer_lists_is_deleted(lake, land):
    land("20261201T000000Z", *[("release", str(n), 1, release()) for n in range(9)])
    load(lake)
    land("20261202T000000Z", ("present", "release", 2, listing(*map(str, range(1, 9)))))
    load(lake)
    assert [key for key, deleted in releases(lake, "key, deleted") if deleted == "True"] == ["0"]


def test_a_list_that_lost_most_records_is_not_believed(lake, land):
    land("20261201T000000Z", *[("release", str(n), 1, release()) for n in range(9)])
    load(lake)
    land("20261202T000000Z", ("present", "release", 2, listing("1", "2")))
    with pytest.raises(Exception, match=r"jira lists 2 of 9 known records of releases") as failure:
        load(lake)
    assert SuspiciousDeletion.__name__ in str(failure.value)
    assert {deleted for _, deleted in releases(lake, "key, deleted")} == {"False"}


def test_silver_built_anew_is_the_same(lake, land):
    land("20261201T000000Z", ("access", "POL", 1, {"readers": ["a"]}), ("release", "1", 1, release(), "POL"))
    load(lake)
    land("20261202T000000Z", ("access", "POL", 2, {"readers": ["b"]}), ("release", "2", 2, release(), "POL"))
    land("20261203T000000Z", ("release", "1", 3, None))
    load(lake)
    columns = "key, name, release_date, access, deleted, batch_id"
    before, entries = releases(lake, columns), lake.read("silver", "access_entries").collect()
    rebuild_silver(lake)
    assert releases(lake, columns) == before
    assert [(row.key, row.readers) for row in entries] == [("jira/POL", ["b"])]
