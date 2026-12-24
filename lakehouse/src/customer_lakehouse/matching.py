"""Which records of the five systems mean the same customer.

The numbered accounts in Salesforce are the customers. Every other mention is tied to one of them by
its web domain, else by its name, else by its name with one typing error. Where two customers fit
equally well or none does, nobody guesses: the mention waits for a person, whose decision is kept in
``decisions/customer_matches.jsonl`` and wins over everything else."""

from pyspark.errors import AnalysisException
from pyspark.sql import DataFrame

from customer_lakehouse import names
from customer_lakehouse.company import Company
from customer_lakehouse.lake import Lake

DECISION = "system STRING, kind STRING, key STRING, customer_id STRING"

# A customer's web domains are those of its website and of the people who work there.
CUSTOMERS = """
SELECT a.number AS customer_id, a.key AS account_key, name_parts(a.name) AS parts,
       array_distinct(array_compact(concat(array(domain_of(a.website)), collect_list(domain_of(c.email))))) AS domains
FROM accounts a LEFT JOIN contacts c ON c.account_id = a.key
WHERE a.number IS NOT NULL
GROUP BY a.number, a.key, a.name, a.website
"""

# Everything that names a customer: who says so, and the name or the domain it uses.
MENTIONS = """
WITH said AS (
  SELECT 'salesforce' AS system, 'account' AS kind, key, name, domain_of(website) AS domain
  FROM accounts WHERE number IS NULL
  UNION ALL
  SELECT 'servicenow', 'account', key, name, domain_of(website) FROM support_accounts
  UNION ALL
  SELECT 'jira', 'label', label, replace(substring(label, 6), '-', ' '), NULL
  FROM (SELECT explode(labels) AS label FROM issues) WHERE label LIKE 'cust-%'
  UNION ALL
  SELECT 'microsoft', 'folder', folder, folder, NULL
  FROM files WHERE folder <> '' AND site IN (SELECT site FROM {customer_sites})
  UNION ALL
  SELECT 'microsoft', 'domain', domain, NULL, domain
  FROM (SELECT domain_of(email) AS domain
        FROM (SELECT explode(concat(array(sender_email), recipients)) AS email FROM mails))
  WHERE domain <> {own_domain}
  UNION ALL
  SELECT 'reading', 'party', party, party, NULL FROM contract_terms WHERE party IS NOT NULL
)
SELECT system, kind, key, name, domain, name_parts(name) AS parts FROM (SELECT DISTINCT * FROM said)
"""

# Life insurers often have a sister with the same name, so that word must agree on both sides.
CANDIDATES = """
WITH found AS (
  SELECT m.system, m.kind, m.key, c.customer_id, 'domain' AS how, 2.0D AS score
  FROM mentions m
  JOIN (SELECT customer_id, explode(domains) AS domain FROM numbered) c ON c.domain = m.domain
  UNION ALL
  SELECT system, kind, key, customer_id, if(score = 1, 'name', 'name with one typo'), score
  FROM (
    SELECT DISTINCT m.system, m.kind, m.key, c.customer_id, likeness(m.stem, c.stem) AS score
    FROM (SELECT system, kind, key, parts.stem, parts.life, explode(parts.typo_keys) AS typo_key FROM mentions) m
    JOIN (SELECT customer_id, parts.stem, parts.life, explode(parts.typo_keys) AS typo_key FROM numbered) c
      ON c.typo_key = m.typo_key AND c.life = m.life
  ) WHERE score > 0
), best AS (
  SELECT DISTINCT system, kind, key, customer_id, how, score
  FROM (SELECT *, rank() OVER (PARTITION BY system, kind, key ORDER BY score DESC) AS place FROM found)
  WHERE place = 1
)
SELECT *, count(*) OVER (PARTITION BY system, kind, key) AS fitting FROM best
"""

MATCHES = """
SELECT 'salesforce' AS system, 'account' AS kind, account_key AS key, customer_id,
       'account number' AS how, 1.0D AS score
FROM numbered
UNION ALL
SELECT system, kind, key, customer_id, 'a person', 1.0D FROM decisions
UNION ALL
SELECT system, kind, key, customer_id, how, score FROM candidates
WHERE fitting = 1 AND NOT EXISTS (SELECT 1 FROM decisions d WHERE d.system = candidates.system
                                  AND d.kind = candidates.kind AND d.key = candidates.key)
"""

TO_REVIEW = """
SELECT m.system, m.kind, m.key, m.name, m.domain, c.customers
FROM mentions m
LEFT ANTI JOIN customer_matches d ON d.system = m.system AND d.kind = m.kind AND d.key = m.key
LEFT JOIN (SELECT system, kind, key, array_sort(collect_set(customer_id)) AS customers
           FROM candidates GROUP BY system, kind, key) c
  ON c.system = m.system AND c.kind = m.kind AND c.key = m.key
"""


def match_customers(lake: Lake, company: Company) -> None:
    """Needs the views of ``register_silver`` and adds ``customer_matches`` to them."""
    spark = lake.spark
    spark.udf.register("name_parts", _name_parts, "stem STRING, life BOOLEAN, typo_keys ARRAY<STRING>")
    spark.udf.register("domain_of", names.domain_of, "string")
    spark.udf.register("likeness", names.likeness, "double")
    sites = spark.createDataFrame([(site,) for site in company.customer_sites], "site STRING")
    held = {
        "numbered": spark.sql(CUSTOMERS).persist(),
        "mentions": spark.sql(MENTIONS, customer_sites=sites, own_domain=company.own_domain).persist(),
    }
    try:
        for name, rows in held.items():
            rows.createOrReplaceTempView(name)
        _decisions(lake).createOrReplaceTempView("decisions")
        spark.sql(CANDIDATES).createOrReplaceTempView("candidates")
        lake.replace("silver", "customer_matches", spark.sql(MATCHES))
        lake.read("silver", "customer_matches").createOrReplaceTempView("customer_matches")
        lake.replace("silver", "matches_to_review", spark.sql(TO_REVIEW))
        lake.read("silver", "matches_to_review").createOrReplaceTempView("matches_to_review")
    finally:
        for rows in held.values():
            rows.unpersist()


def _name_parts(name: str | None) -> tuple[str, bool, list[str]]:
    parts = names.parts_of(name or "")
    return parts.stem, parts.life, names.typo_keys(parts.stem)


def _decisions(lake: Lake) -> DataFrame:
    """A decision about a customer that no longer exists does not count."""
    reader = lake.spark.read.schema(DECISION)
    try:
        made = reader.json(f"{lake.files}/decisions/customer_matches.jsonl")
    except AnalysisException as e:
        if "PATH_NOT_FOUND" not in str(e):
            raise
        made = lake.spark.createDataFrame([], DECISION)
    return made.join(lake.spark.table("numbered").select("customer_id"), "customer_id", "left_semi")
