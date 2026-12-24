"""The business facts, one query for each table. ``session.now`` and ``session.today`` are the moment
they are built for. Every table has ``readers``; a fact made from several records gets those who may
read all of them."""

CUSTOMERS = """
SELECT a.number AS customer_id, a.name, a.country, a.tier, a.website,
       lower(a.owner_email) AS owner_email, lower(a.manager_email) AS manager_email,
       parent.customer_id AS parent_id, CAST(a.created_at AS DATE) AS customer_since,
       concat('salesforce/Account/', a.key) AS origin, a.readers
FROM accounts a
LEFT JOIN customer_matches parent
  ON parent.system = 'salesforce' AND parent.kind = 'account' AND parent.key = a.parent_id
WHERE a.number IS NOT NULL
"""

STAFF = """
SELECT key AS person_id, name, email, title, readers FROM people
"""

CONTACTS = """
SELECT c.key AS contact_id, m.customer_id, c.name, c.title, c.email, c.left_on,
       concat('salesforce/Contact/', c.key) AS origin, c.readers
FROM contacts c
JOIN customer_matches m ON m.system = 'salesforce' AND m.kind = 'account' AND m.key = c.account_id
"""

PRODUCTS = """
SELECT product AS product_id, max(product_name) AS name, max_by(readers, size(readers)) AS readers
FROM issues WHERE NOT is_restricted GROUP BY product
"""

RELEASES = """
SELECT concat(product, ' ', name) AS release_id, product AS product_id, name, is_released, release_date, readers
FROM releases
"""

ISSUES = """
SELECT i.key AS issue_key, i.product AS product_id, i.kind, i.summary, i.description, i.priority, i.status,
       i.is_done, r.release_id, i.created_at, concat('jira/', i.key) AS origin, i.readers
FROM issues i
LEFT JOIN gold_releases r ON r.product_id = i.product AND r.name = i.release
"""

ISSUE_CUSTOMERS = """
SELECT DISTINCT i.key AS issue_key, m.customer_id, i.readers
FROM (SELECT key, readers, explode(labels) AS label FROM issues) i
JOIN customer_matches m ON m.system = 'jira' AND m.kind = 'label' AND m.key = i.label
"""

OPPORTUNITIES = """
WITH steps AS (
  SELECT opportunity_id, close_date, valid_from,
         lag(close_date) OVER (PARTITION BY opportunity_id ORDER BY valid_from, key) AS before
  FROM opportunity_versions
), moves AS (
  SELECT opportunity_id, min_by(close_date, valid_from) AS first_close_date,
         CAST(count_if(close_date > before) AS INT) AS times_moved
  FROM steps GROUP BY opportunity_id
)
SELECT o.key AS opportunity_id, m.customer_id, o.name, o.kind, o.stage, o.close_date,
       coalesce(v.first_close_date, o.close_date) AS first_close_date,
       coalesce(v.times_moved, 0) AS times_moved, o.forecast_category, o.next_step,
       lower(o.owner_email) AS owner_email, NOT o.is_closed AS is_open, o.is_won,
       concat('salesforce/Opportunity/', o.key) AS origin, o.readers
FROM opportunities o
JOIN customer_matches m ON m.system = 'salesforce' AND m.kind = 'account' AND m.key = o.account_id
LEFT JOIN moves v ON v.opportunity_id = o.key
"""

PRICES = """
SELECT o.key AS opportunity_id, o.amount, o.currency,
       coalesce(e.readers, CAST(array() AS ARRAY<STRING>)) AS readers
FROM opportunities o
JOIN gold_opportunities known ON known.opportunity_id = o.key
LEFT JOIN access_entries e ON e.key = concat('salesforce/price/', o.key)
WHERE o.amount IS NOT NULL AND o.currency IS NOT NULL
"""

FORECASTS = """
SELECT f.key AS forecast_id, p.key AS person_id, f.quarter, f.kind, f.amount, f.currency, f.submitted_at,
       f.submitted_at = max(f.submitted_at) OVER (PARTITION BY f.email, f.quarter, f.kind) AS is_latest,
       f.readers
FROM forecasts f JOIN people p ON p.email = f.email
"""

# A file belongs to the customer whose folder it is in, a mail to the one customer it was exchanged
# with. A mail lies in several mailboxes and is one document that all their owners may read.
DOCUMENTS = """
WITH sent AS (
  SELECT message_id, min_by(subject, key) AS subject, min(sent_at) AS sent_at,
         min_by(sender_name, key) AS sender, min_by(sender_email, key) AS sender_email,
         min_by(recipients, key) AS recipients,
         array_sort(array_distinct(flatten(collect_list(readers)))) AS readers
  FROM mails GROUP BY message_id
), partners AS (
  SELECT message_id, min(m.customer_id) AS customer_id
  FROM (SELECT message_id, explode(concat(array(sender_email), recipients)) AS email FROM sent) a
  JOIN customer_matches m
    ON m.system = 'microsoft' AND m.kind = 'domain' AND m.key = substring_index(a.email, '@', -1)
  GROUP BY message_id HAVING count(DISTINCT m.customer_id) = 1
), papers AS (
  SELECT document, CASE WHEN amendment = 0 THEN 'contract' ELSE 'amendment' END AS kind, party FROM contract_terms
)
SELECT concat('file/', f.key) AS document_id, f.name AS title,
       coalesce(p.kind, CASE f.site WHEN 'Releases' THEN 'release notes' WHEN 'Customer Success' THEN 'meeting notes'
                        ELSE 'file' END) AS kind,
       coalesce(folder.customer_id, party.customer_id) AS customer_id,
       f.modified_at AS happened_at, f.author, f.url, x.by_ocr, x.confidence, f.readers
FROM files f
LEFT JOIN document_texts x ON x.document = concat('file/', f.key)
LEFT JOIN papers p ON p.document = concat('file/', f.key)
LEFT JOIN customer_matches folder
  ON folder.system = 'microsoft' AND folder.kind = 'folder' AND folder.key = f.folder
LEFT JOIN customer_matches party ON party.system = 'reading' AND party.kind = 'party' AND party.key = p.party
UNION ALL
SELECT concat('mail/', s.message_id), s.subject, 'e-mail', c.customer_id, s.sent_at, s.sender,
       CAST(NULL AS STRING), false, CAST(NULL AS DOUBLE), s.readers
FROM sent s LEFT JOIN partners c ON c.message_id = s.message_id
"""

# A case and a defect are read like documents too: their text often says what no field does.
PASSAGES = """
SELECT concat(p.document, '#', p.number) AS passage_id, 'Document' AS parent_label, d.document_id AS parent_id,
       d.title, p.number, p.page, p.heading, p.text, d.by_ocr, d.customer_id, d.happened_at, d.readers
FROM passages p
JOIN document_texts x ON x.document = p.document AND x.version = p.version
JOIN gold_documents d ON d.document_id = p.document
UNION ALL
SELECT concat('case/', number), 'Case', number, concat(number, ': ', subject), 0, NULL, NULL,
       concat_ws('\n', subject, description), false, customer_id, opened_at, readers
FROM gold_cases
UNION ALL
SELECT concat('issue/', issue_key), 'Issue', issue_key, concat(issue_key, ': ', summary), 0, NULL, NULL,
       concat_ws('\n', summary, description), false, CAST(NULL AS STRING), created_at, readers
FROM gold_issues
"""

CASES = """
SELECT c.number, m.customer_id, p.product_id, c.release, c.contact, c.subject, c.description, c.priority,
       c.state, c.team, c.issue_key AS linked_issue, c.opened_at, c.responded_at, c.resolved_at,
       CAST(c.opened_at AS DATE) AS opened_on,
       c.resolved_at IS NULL AS is_open,
       CAST(round((unix_timestamp(c.responded_at) - unix_timestamp(c.opened_at)) / 3600, 2) AS DOUBLE)
         AS response_hours,
       concat('servicenow/sn_customerservice_case/', c.key) AS origin, c.readers
FROM support_cases c
JOIN customer_matches m ON m.system = 'servicenow' AND m.kind = 'account' AND m.key = c.account_key
LEFT JOIN gold_products p ON p.name = c.product_name
"""

# Support links some cases to a defect in the field for it and mentions others only in the text.
CASE_ISSUES = r"""
SELECT DISTINCT c.number, i.issue_key, c.readers
FROM (
  SELECT number, readers, linked_issue AS issue_key FROM gold_cases WHERE linked_issue IS NOT NULL
  UNION ALL
  SELECT number, readers,
         explode(regexp_extract_all(concat_ws(' ', subject, description), '\\b([A-Z]{2,10}-[0-9]+)\\b', 1))
  FROM gold_cases
) c
JOIN gold_issues i ON i.issue_key = c.issue_key
"""

# One row for each signed paper. An amendment repeats only what it changes.
CONTRACT_PAPERS = """
SELECT t.contract AS contract_id, t.document AS document_id, d.customer_id, t.amendment, t.signed_on, t.starts_on,
       t.ends_on, t.notice_days, t.renewal_months, t.uplift_cap_pct, t.p1_response_hours, t.annual_fee, t.currency,
       t.products, t.passages, d.readers
FROM contract_terms t
JOIN document_texts x ON x.document = t.document AND x.version = t.version
JOIN gold_documents d ON d.document_id = t.document
WHERE t.signed_on <= session.today
"""


def _latest(column: str) -> str:
    """What the newest paper that mentions this term says."""
    return f"max_by({column}, struct(signed_on, amendment)) FILTER (WHERE {column} IS NOT NULL) AS {column}"


# A term that has run out renewed itself, so its end moves on by whole renewal periods.
CONTRACTS = f"""
WITH terms AS (
  SELECT contract_id, min_by(customer_id, amendment) AS customer_id, min(signed_on) AS signed_on,
         {_latest("starts_on")},
         {_latest("ends_on")},
         {_latest("notice_days")},
         {_latest("renewal_months")},
         {_latest("uplift_cap_pct")},
         {_latest("p1_response_hours")},
         {_latest("annual_fee")},
         {_latest("currency")},
         {_latest("products")},
         CAST(count_if(amendment > 0) AS INT) AS amendments,
         array_sort(collect_list(document_id)) AS documents, meet_readers(collect_list(readers)) AS readers
  FROM gold_contract_papers GROUP BY contract_id
), current AS (
  SELECT *, CASE WHEN ends_on >= session.today OR renewal_months IS NULL THEN ends_on
                 ELSE add_months(ends_on, CAST(renewal_months
                   * ceil(months_between(session.today, ends_on) / renewal_months) AS INT))
            END AS term_ends_on
  FROM terms
)
SELECT contract_id, customer_id, signed_on, starts_on, term_ends_on AS ends_on, notice_days,
       date_sub(term_ends_on, notice_days) AS last_notice_day, renewal_months, uplift_cap_pct, p1_response_hours,
       annual_fee, currency, products, amendments, documents, readers
FROM current
"""

# What was agreed on the day the case was opened counts, not what an amendment says since.
# Compared to the second: rounded hours would turn two hours and three minutes into two hours.
LATE_ANSWERS = """
SELECT * EXCEPT (seconds), CAST(round(seconds / 3600, 2) AS DOUBLE) AS response_hours FROM (
  SELECT c.number, c.customer_id, c.opened_at, c.responded_at IS NULL AS is_waiting,
         max_by(p.p1_response_hours, struct(p.signed_on, p.amendment)) AS allowed_hours,
         min(p.contract_id) AS contract_id, meet_readers(array_append(collect_list(p.readers), c.readers)) AS readers,
         unix_timestamp(coalesce(c.responded_at, session.now)) - unix_timestamp(c.opened_at) AS seconds
  FROM gold_cases c
  JOIN gold_contract_papers p ON p.customer_id = c.customer_id AND p.signed_on <= CAST(c.opened_at AS DATE)
  WHERE c.priority = 1 AND p.p1_response_hours IS NOT NULL
  GROUP BY c.number, c.customer_id, c.opened_at, c.responded_at, c.readers
)
WHERE seconds > allowed_hours * 3600
"""
