"""Bronze: every record of every finished batch, once, exactly as it was received."""

from pyspark.errors import AnalysisException
from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from customer_lakehouse.lake import Lake

SCHEMA = (
    "system STRING, entity STRING, key STRING, changed_at TIMESTAMP, access STRING, deleted BOOLEAN, "
    "body STRING, batch_id STRING"
)
# Spark puts a line it cannot parse into ``broken``.
LANDED = SCHEMA.replace("batch_id STRING", "broken STRING")
MANIFEST = "system STRING, batch_id STRING, files ARRAY<STRUCT<path: STRING, rows: BIGINT>>"


class BatchDamaged(Exception):
    """A batch does not contain what its manifest promises."""


def load_bronze(lake: Lake) -> int:
    """Adds the batches that are new. All of them arrive in one commit or none does."""
    manifests = _manifests(lake)
    if manifests is None:
        return 0
    if lake.exists("bronze", "records"):
        loaded = lake.read("bronze", "records").select("system", "batch_id").distinct()
        manifests = manifests.join(loaded, ["system", "batch_id"], "left_anti")
    files = manifests.select("batch_id", F.explode("files").alias("file")).select("batch_id", "file.*").collect()
    if not files:
        return 0
    rows = _read(lake, [f"{lake.files}/{file.path}" for file in files]).cache()
    try:
        _compare(rows, {file.path: file.rows for file in files})
        batches = rows.drop("broken", "file").withColumn("loaded_at", F.current_timestamp())
        lake.append("bronze", "records", batches, partition_by=("system",))
        return rows.count()
    finally:
        rows.unpersist()


def _manifests(lake: Lake) -> DataFrame | None:
    reader = lake.spark.read.schema(MANIFEST).option("multiLine", True)
    try:
        return reader.json(f"{lake.files}/batches/*/*/manifest.json")
    except AnalysisException as e:
        if "PATH_NOT_FOUND" in str(e):
            return None
        raise


def _read(lake: Lake, paths: list[str]) -> DataFrame:
    reader = lake.spark.read.schema(LANDED).option("columnNameOfCorruptRecord", "broken")
    path = F.regexp_extract(F.col("_metadata.file_path"), r"(batches/.+)$", 1)
    return reader.json(paths).select("*", path.alias("file")).withColumn("batch_id", F.split("file", "/")[2])


def _compare(rows: DataFrame, expected: dict[str, int]) -> None:
    counted = rows.groupBy("file").agg(F.count("*").alias("rows"), F.count("broken").alias("broken")).collect()
    found = {row.file: row.rows - row.broken for row in counted}
    damaged = sorted(path for path, count in expected.items() if found.get(path, 0) != count)
    if damaged:
        raise BatchDamaged(f"{len(damaged)} landed files differ from their manifest, first {damaged[0]}")
