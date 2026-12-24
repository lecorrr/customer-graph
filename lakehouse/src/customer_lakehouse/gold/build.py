"""Builds the gold tables, checks them, and only then publishes them.

Delta keeps the versions of every table. New versions are written first and checked together; the
last step adds a row to ``publications`` that names the versions belonging together. Readers go by
that row, so they never see half a build or one that failed its checks."""

import json
import re
import uuid
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

from customer_lakehouse.gold import facts, graph_tables, reporting, risk
from customer_lakehouse.gold.quality import Finding, check, require
from customer_lakehouse.lake import Lake
from customer_lakehouse.names import same_feature

TABLES: Mapping[str, str] = {
    "customers": facts.CUSTOMERS,
    "staff": facts.STAFF,
    "contacts": facts.CONTACTS,
    "products": facts.PRODUCTS,
    "releases": facts.RELEASES,
    "issues": facts.ISSUES,
    "issue_customers": facts.ISSUE_CUSTOMERS,
    "opportunities": facts.OPPORTUNITIES,
    "prices": facts.PRICES,
    "forecasts": facts.FORECASTS,
    "documents": facts.DOCUMENTS,
    "cases": facts.CASES,
    "case_issues": facts.CASE_ISSUES,
    "passages": facts.PASSAGES,
    "contract_papers": facts.CONTRACT_PAPERS,
    "contracts": facts.CONTRACTS,
    "late_answers": facts.LATE_ANSWERS,
    "promises_made": risk.PROMISES_MADE,
    "promised_features": risk.PROMISED_FEATURES,
    "commitments": risk.COMMITMENTS,
    "risk_signals": risk.RISK_SIGNALS,
    "nodes": graph_tables.nodes_query(),
    "edges": graph_tables.edges_query(),
    "calendar": reporting.CALENDAR,
    "access_people": reporting.ACCESS_PEOPLE,
}
TABLES_AT_ONCE = 4


def build_gold(lake: Lake, now: datetime) -> list[Finding]:
    """Gold as of ``now``, from the views of silver and of the matching. Raises ``QualityFailed``
    and publishes nothing if a check fails."""
    lake.spark.udf.register("same_feature", same_feature, "double")
    # Variables, because Delta's SQL parser loses the parameters of ``spark.sql`` on Spark 4.1.
    moment = now.astimezone(UTC).isoformat()
    lake.spark.sql(f"DECLARE OR REPLACE VARIABLE now TIMESTAMP DEFAULT TIMESTAMP '{moment}'")
    lake.spark.sql(f"DECLARE OR REPLACE VARIABLE today DATE DEFAULT DATE '{moment[:10]}'")
    with ThreadPoolExecutor(TABLES_AT_ONCE) as pool:
        for tables in in_order(TABLES):
            for task in [pool.submit(_build, lake, name) for name in tables]:
                task.result()
    findings = check(lake.spark)
    require(findings)
    versions = json.dumps({name: lake.version("gold", name) for name in TABLES}, sort_keys=True)
    row = lake.spark.createDataFrame(
        [(uuid.uuid4().hex, now, versions, _last_batches(lake))],
        "id STRING, as_of TIMESTAMP, versions STRING, last_batches STRING",
    )
    lake.append("gold", "publications", row)
    return findings


def _last_batches(lake: Lake) -> str:
    """Which batch of each system is the newest one in these tables. It tells how old the data is."""
    batches = lake.read("bronze", "records").groupBy("system").agg(F.max("batch_id").alias("last")).collect()
    return json.dumps({row.system: row.last for row in batches}, sort_keys=True)


def in_order(tables: Mapping[str, str]) -> list[list[str]]:
    """Groups of tables that can be built side by side: each reads only tables of earlier groups."""
    waiting = {name: set(re.findall(r"\bgold_(\w+)", query)) & tables.keys() for name, query in tables.items()}
    groups = []
    while waiting:
        ready = [name for name, needs in waiting.items() if not needs & waiting.keys()]
        if not ready:
            raise ValueError(f"these tables need each other: {', '.join(waiting)}")
        groups.append(ready)
        for name in ready:
            del waiting[name]
    return groups


def _build(lake: Lake, name: str) -> None:
    rows = lake.spark.sql(TABLES[name])
    if name == "risk_signals":
        rows = rows.withColumn("signal_id", _short_hash("customer_id", "kind", "source_label", "source_id", "text"))
    if "readers" in rows.columns:
        rows = rows.withColumn("access_id", _access_id(rows))
    lake.replace("gold", name, rows)
    lake.read("gold", name).createOrReplaceTempView(f"gold_{name}")


def _short_hash(*columns: str) -> Column:
    return F.substring(F.sha2(F.concat_ws("|", *columns), 256), 1, 16)


def _access_id(rows: DataFrame) -> Column:
    """The same for the same readers, so that a report can filter by it."""
    return F.substring(F.sha2(F.concat_ws(",", F.array_sort(rows.readers)), 256), 1, 16)
