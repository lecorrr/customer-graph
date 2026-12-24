"""Silver as SQL views: only what exists, and each row with its readers."""

from functools import partial

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from customer_lakehouse.bronze import SCHEMA
from customer_lakehouse.entities import ENTITIES, Entity
from customer_lakehouse.lake import Lake
from customer_lakehouse.readers import meet_readers, people_of
from customer_lakehouse.silver import parse


def register_silver(lake: Lake) -> None:
    """After this, SQL finds every silver table under its name, and the functions of ``readers``."""
    entries = lake.read("silver", "access_entries").where("NOT deleted").select("key", "readers")
    entries.createOrReplaceTempView("access_entries")
    for entity in ENTITIES:
        rows = _live(lake, entity).withColumn("entry", F.concat(F.lit(f"{entity.system}/"), "access"))
        # Without an entry nobody may read the record, which is not the same as everybody.
        nobody = F.array().cast("array<string>")
        joined = rows.join(entries.withColumnRenamed("key", "entry"), "entry", "left")
        joined.withColumn("readers", F.coalesce("readers", nobody)).createOrReplaceTempView(entity.table)
    members: dict[str, set[str]] = {}
    for person in _live(lake, _PEOPLE).select("key", "groups").collect():
        for group in person.groups:
            members.setdefault(group, set()).add(person.key)
    known = {group: frozenset(people) for group, people in members.items()}
    lake.spark.udf.register("meet_readers", partial(meet_readers, members=known), "array<string>")
    lake.spark.udf.register("people_of", lambda readers: sorted(people_of(readers, known)), "array<string>")


_PEOPLE = next(entity for entity in ENTITIES if entity.table == "people")


def _live(lake: Lake, entity: Entity) -> DataFrame:
    if lake.exists("silver", entity.table):
        return lake.read("silver", entity.table).where("NOT deleted")
    # Nothing of this kind has arrived yet, for example before the first document was read.
    return parse(entity, lake.spark.createDataFrame([], SCHEMA))
