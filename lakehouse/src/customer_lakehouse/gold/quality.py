"""Checks on gold before anybody sees it. A failed check stops the run, and the tables from the run
before stay in use."""

from dataclasses import dataclass

from pyspark.sql import SparkSession

KEYS = {
    "customers": "customer_id", "staff": "person_id", "contacts": "contact_id", "products": "product_id",
    "releases": "release_id", "issues": "issue_key", "opportunities": "opportunity_id", "prices": "opportunity_id",
    "forecasts": "forecast_id", "contracts": "contract_id", "cases": "number", "commitments": "commitment_id",
    "documents": "document_id", "passages": "passage_id", "risk_signals": "signal_id", "calendar": "day",
    "late_answers": "number", "nodes": "label, id",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Rule:
    """``query`` gives one row: how many break the rule, and of how many."""

    name: str
    query: str
    allowed_share: float = 0.0


@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    broken: int
    total: int
    allowed_share: float

    @property
    def passed(self) -> bool:
        return self.broken <= self.total * self.allowed_share


class QualityFailed(Exception):
    """Gold is not fit to be published."""


def _share(table: str, condition: str) -> str:
    return f"SELECT count_if({condition}), count(*) FROM {table}"


RULES = (
    *(
        Rule(
            f"{table}: one row for each {key}",
            f"SELECT count(*) - count(DISTINCT {key}) + count_if(({key}) IS NULL), count(*) FROM gold_{table}",
        )
        for table, key in KEYS.items()
    ),
    *(
        Rule(f"{table}: every row says who may read it", _share(f"gold_{table}", "readers IS NULL"))
        for table in ("nodes", "edges", "passages")
    ),
    Rule(
        # A fact from two sources has no reader if nobody may read both. Many of them mean a wrong rule.
        "nodes: facts that nobody may read",
        _share("gold_nodes", "size(readers) = 0"),
        allowed_share=0.02,
    ),
    Rule(
        "edges: both ends exist",
        """SELECT count_if(a.id IS NULL OR b.id IS NULL), count(*) FROM gold_edges e
        LEFT JOIN gold_nodes a ON a.label = e.start_label AND a.id = e.start_id
        LEFT JOIN gold_nodes b ON b.label = e.end_label AND b.id = e.end_id""",
    ),
    Rule(
        "passages: the record they belong to exists",
        """SELECT count_if(n.id IS NULL), count(*) FROM gold_passages p
        LEFT JOIN gold_nodes n ON n.label = p.parent_label AND n.id = p.parent_id""",
    ),
    Rule("contracts: end after their start", _share("gold_contracts", "ends_on <= starts_on")),
    Rule(
        "contracts: a notice period of 1 to 365 days",
        _share("gold_contracts", "notice_days IS NULL OR notice_days NOT BETWEEN 1 AND 365"),
    ),
    Rule("contracts: belong to a customer", _share("gold_contracts", "customer_id IS NULL")),
    Rule("cases: answered after they were opened", _share("gold_cases", "response_hours < 0")),
    Rule(
        "cases: belong to a known customer",
        """SELECT count_if(c.number IS NULL), count(*) FROM support_cases s
        LEFT JOIN gold_cases c ON c.number = s.number""",
        allowed_share=0.02,
    ),
    Rule(
        "customers: mentions that a person has to decide",
        """SELECT (SELECT count(*) FROM matches_to_review),
        (SELECT count(*) FROM matches_to_review) + (SELECT count(*) FROM customer_matches)""",
        allowed_share=0.05,
    ),
    Rule(
        "documents: files that nobody could read",
        """SELECT count_if(x.document IS NULL), count(*) FROM files f
        LEFT JOIN document_texts x ON x.document = concat('file/', f.key) WHERE f.content IS NOT NULL""",
        allowed_share=0.05,
    ),
)  # fmt: skip


def check(spark: SparkSession, rules: tuple[Rule, ...] = RULES) -> list[Finding]:
    query = "\nUNION ALL\n".join(
        f"SELECT {number} AS number, * FROM ({rule.query}) AS counted(broken, total)"
        for number, rule in enumerate(rules)
    )
    counted = {row.number: row for row in spark.sql(query).collect()}
    return [
        Finding(rule.name, counted[number].broken, counted[number].total, rule.allowed_share)
        for number, rule in enumerate(rules)
    ]


def require(findings: list[Finding]) -> None:
    failed = [f"{f.rule} ({f.broken} of {f.total})" for f in findings if not f.passed]
    if failed:
        raise QualityFailed("; ".join(failed))
