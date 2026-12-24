"""Where the tables are. Fabric shows ``Tables/<schema>/<table>`` in its catalog by itself, so
writing to paths gives the same result there and in a local folder."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import pyspark
from delta import DeltaTable
from pyspark.sql import DataFrame, SparkSession


@dataclass(frozen=True, slots=True)
class Lake:
    spark: SparkSession
    tables: str
    files: str

    def path(self, layer: str, table: str) -> str:
        return f"{self.tables}/{layer}/{table}"

    def exists(self, layer: str, table: str) -> bool:
        return DeltaTable.isDeltaTable(self.spark, self.path(layer, table))

    def read(self, layer: str, table: str) -> DataFrame:
        return self.spark.read.format("delta").load(self.path(layer, table))

    def table(self, layer: str, table: str) -> DeltaTable:
        return DeltaTable.forPath(self.spark, self.path(layer, table))

    def append(self, layer: str, table: str, rows: DataFrame, partition_by: tuple[str, ...] = ()) -> None:
        writer = rows.write.format("delta").mode("append")
        if partition_by:
            writer = writer.partitionBy(*partition_by)
        writer.save(self.path(layer, table))

    def replace(self, layer: str, table: str, rows: DataFrame) -> None:
        """The whole table in one commit: readers see the old content or the new, never a mixture."""
        writer = rows.write.format("delta").mode("overwrite").option("overwriteSchema", "true")
        writer.save(self.path(layer, table))

    def version(self, layer: str, table: str) -> int:
        latest = self.table(layer, table).history(1).select("version").first()
        assert latest is not None
        return int(latest.version)

    def create(self, layer: str, table: str, like: DataFrame) -> None:
        if not self.exists(layer, table):
            self.append(layer, table, like.limit(0))


def onelake(spark: SparkSession, workspace: str, lakehouse: str) -> Lake:
    """The lakehouse in Fabric, named by the ids of its workspace and of itself."""
    if not (workspace and lakehouse):
        raise ValueError("the ids of the workspace and the lakehouse are needed")
    root = f"abfss://{workspace}@onelake.dfs.fabric.microsoft.com/{lakehouse}"
    return Lake(spark, f"{root}/Tables", f"{root}/Files")


def local_session(name: str = "customer-lakehouse", cores: int = 4) -> SparkSession:
    """Spark on this machine with the versions of Fabric's runtime. In Fabric the session is given."""
    # Spark's workers would start whatever ``python3`` is on the path, without our packages.
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    builder = (
        SparkSession.builder.appName(name)
        .master(f"local[{cores}]")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        # The data is small: many partitions would only cost time.
        .config("spark.sql.shuffle.partitions", str(cores))
        .config("spark.databricks.delta.snapshotPartitions", "2")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.driver.memory", "3g")
        # Everything runs in this process; the machine's own name may lead nowhere.
        .config("spark.driver.host", "127.0.0.1")
        .config("spark.driver.bindAddress", "127.0.0.1")
        .config("spark.log.level", "ERROR")
    )
    if not has_delta():
        from delta import configure_spark_with_delta_pip

        builder = configure_spark_with_delta_pip(builder)
    session: SparkSession = builder.getOrCreate()
    return session


def has_delta() -> bool:
    """Whether Delta's Java part lies beside Spark's own, as in the demo's image. Otherwise Spark
    fetches it once and keeps it in the home folder."""
    return any((Path(pyspark.__file__).parent / "jars").glob("*delta-spark_*.jar"))
