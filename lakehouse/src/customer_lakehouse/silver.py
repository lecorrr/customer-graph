"""Silver: one typed table for each kind of record, with the latest version of every record.

Bronze is read as a stream that stops when it has caught up, so every run handles what is new and a
run that died is repeated. Repeating is harmless: every write is a merge on the record's key. When a
column is added or changes its type, ``rebuild_silver`` makes the tables anew from bronze."""

from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Lock

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

from customer_lakehouse.entities import ENTITIES, Entity
from customer_lakehouse.lake import Lake

BRONZE_COLUMNS = ("key", "changed_at", "access", "deleted", "batch_id", "body")
ACCESS_BODY = "readers ARRAY<STRING>"
PRESENT_BODY = "keys ARRAY<STRING>"
# A list of existing records that would delete more than this share is taken for a broken answer.
LARGEST_LOSS = 1 / 3
# One unreadable record is set aside. If this share is unreadable, the system changed its format.
LARGEST_QUARANTINE = 1 / 4
# Tables are independent of each other, and Spark has cores to spare while one of them commits.
TABLES_AT_ONCE = 4
_quarantine_lock = Lock()


class SuspiciousDeletion(Exception):
    """A system claims that a large part of its records is gone."""


class FormatChanged(Exception):
    """Much of what a system sent cannot be read any more."""


def load_silver(lake: Lake) -> None:
    query = (
        lake.spark.readStream.format("delta")
        .load(lake.path("bronze", "records"))
        .writeStream.foreachBatch(lambda rows, _: _apply(lake, rows))
        .option("checkpointLocation", f"{lake.files}/_checkpoints/silver")
        .trigger(availableNow=True)
        .start()
    )
    query.awaitTermination()


def rebuild_silver(lake: Lake) -> None:
    """The stream's own position does not change: what it brings next is merged on top as always."""
    for entity in ENTITIES:
        lake.replace("silver", entity.table, _empty(lake, entity))
    _apply(lake, lake.read("bronze", "records"), largest_loss=1.0)


def _empty(lake: Lake, entity: Entity) -> DataFrame:
    return parse(entity, lake.read("bronze", "records").limit(0)).drop("body")


def _apply(lake: Lake, rows: DataFrame, largest_loss: float = LARGEST_LOSS) -> None:
    """One batch of the stream. The deletions come last, once every table has its new rows."""
    rows = rows.persist()
    try:
        kinds = {(row.system, row.entity) for row in rows.select("system", "entity").distinct().collect()}
        steps = [partial(_merge_entity, lake, e, rows) for e in ENTITIES if (e.system, e.entity) in kinds]
        if any(kind == "access" for _, kind in kinds):
            steps.append(partial(_merge_access, lake, rows))
        with ThreadPoolExecutor(TABLES_AT_ONCE) as pool:
            for step in [pool.submit(step) for step in steps]:
                step.result()
        for system, kind in sorted(kinds):
            if kind == "present":
                _mark_missing(lake, system, rows, largest_loss)
    finally:
        rows.unpersist()


def parse(entity: Entity, rows: DataFrame) -> DataFrame:
    """The typed columns of bronze rows of one kind."""
    return rows.withColumn("b", F.from_json("body", entity.body)).select(
        *BRONZE_COLUMNS, *(F.expr(expression).alias(name) for name, expression in entity.columns.items())
    )


def _merge_entity(lake: Lake, entity: Entity, rows: DataFrame) -> None:
    mine = rows.where((F.col("system") == entity.system) & (F.col("entity") == entity.entity))
    missing = F.array_compact(F.array(*(F.when(F.col(c).isNull(), F.lit(c)) for c in entity.required)))
    # A deleted record may consist of nothing but its key.
    checked = parse(entity, mine).withColumn("missing", F.when(~F.col("deleted"), missing).otherwise(F.array()))
    checked = checked.persist()
    try:
        _quarantine(lake, entity, checked)
        good = checked.where(F.size("missing") == 0).drop("missing", "body")
        _merge(lake, entity.table, _newest(good))
    finally:
        checked.unpersist()


def _latest(rows: DataFrame, *key: str) -> DataFrame:
    order = Window.partitionBy(*key).orderBy(F.col("changed_at").desc(), F.col("batch_id").desc())
    return rows.withColumn("rank", F.row_number().over(order)).where("rank = 1").drop("rank")


def _newest(rows: DataFrame) -> DataFrame:
    """One row per key. A deletion brings nothing but the key, so the content from before it is kept,
    and ``has_content`` says whether these rows held any."""
    everything, moment = F.struct(*rows.columns), F.struct("changed_at", "batch_id")
    with_content = ~F.col("deleted")
    grouped = rows.groupBy("key").agg(
        F.max_by(everything, moment).alias("newest"),
        F.max_by(F.when(with_content, everything), F.when(with_content, moment)).alias("content"),
    )
    state = ("deleted", "changed_at", "batch_id")
    source = F.coalesce("content", "newest")
    return grouped.select(
        *((F.col("newest")[name] if name in state else source[name]).alias(name) for name in rows.columns),
        F.col("content").isNotNull().alias("has_content"),
    )


def _merge(lake: Lake, table: str, rows: DataFrame) -> None:
    """``rows`` has one row per key and says in ``has_content`` whether it is more than a deletion."""
    kept = rows.drop("has_content")
    lake.create("silver", table, kept)
    new: dict[str, str | Column] = {name: f"new.{name}" for name in kept.columns}
    (
        lake.table("silver", table)
        .alias("old")
        .merge(rows.alias("new"), "old.key = new.key")
        .whenMatchedUpdate(condition="new.changed_at >= old.changed_at AND new.has_content", set=new)
        .whenMatchedUpdate(
            condition="new.changed_at >= old.changed_at",
            set={"deleted": "true", "changed_at": "new.changed_at", "batch_id": "new.batch_id"},
        )
        .whenNotMatchedInsert(values=new)
        .execute()
    )


def _quarantine(lake: Lake, entity: Entity, rows: DataFrame) -> None:
    """Sets unreadable records aside with the reason. The good version from before stays in use."""
    bad = rows.where(F.size("missing") > 0)
    count, total = bad.count(), rows.count()
    if count > max(5, total * LARGEST_QUARANTINE):
        example = bad.select(F.array_join("missing", ", ")).first()
        raise FormatChanged(
            f"{count} of {total} new {entity.system} {entity.entity} records cannot be read; "
            f"missing: {example[0] if example else ''}"
        )
    if not count:
        return
    held = bad.select(
        F.lit(entity.system).alias("system"),
        F.lit(entity.entity).alias("entity"),
        "key",
        "batch_id",
        F.concat(F.lit("missing or unreadable: "), F.array_join("missing", ", ")).alias("reason"),
        "body",
    ).dropDuplicates(["key", "batch_id"])
    same = " AND ".join(f"old.{name} = new.{name}" for name in ("system", "entity", "key", "batch_id"))
    with _quarantine_lock:
        lake.create("silver", "quarantined", held)
        target = lake.table("silver", "quarantined").alias("old")
        target.merge(held.alias("new"), same).whenNotMatchedInsertAll().execute()


def _merge_access(lake: Lake, rows: DataFrame) -> None:
    entries = rows.where("entity = 'access'").select(
        F.concat_ws("/", "system", "key").alias("key"),
        "changed_at",
        "deleted",
        "batch_id",
        F.from_json("body", ACCESS_BODY).readers.alias("readers"),
    )
    _merge(lake, "access_entries", _newest(entries))


def _mark_missing(lake: Lake, system: str, rows: DataFrame, largest_loss: float) -> None:
    """Deletes what a system no longer lists, for systems that do not report deletions."""
    lists = _latest(rows.where((F.col("system") == system) & (F.col("entity") == "present")), "key")
    for entity in ENTITIES:
        mine = lists.where(F.col("key") == entity.entity)
        if entity.system != system or mine.isEmpty() or not lake.exists("silver", entity.table):
            continue
        keys = mine.select(F.explode(F.from_json("body", PRESENT_BODY)["keys"]).alias("key"))
        live = lake.read("silver", entity.table).where("NOT deleted")
        total, gone = live.count(), live.join(keys, "key", "left_anti").count()
        if gone > max(5, total * largest_loss):
            raise SuspiciousDeletion(f"{system} lists {total - gone} of {total} known records of {entity.table}")
        if gone:
            (
                lake.table("silver", entity.table)
                .alias("old")
                .merge(keys.alias("new"), "old.key = new.key")
                .whenNotMatchedBySourceUpdate(condition="NOT old.deleted", set={"deleted": "true"})
                .execute()
            )
