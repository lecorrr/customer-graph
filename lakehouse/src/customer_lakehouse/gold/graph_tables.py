"""The nodes and edges of the graph. Names of labels, types and properties are those of the graph's
ontology in ``customer_graph.core.ontology``; a test compares the two."""

# label: (table, id, properties)
NODES = {
    "Customer": ("customers", "customer_id", "name, country, tier, website, customer_since, origin"),
    "Person": ("staff", "person_id", "name, email, title"),
    "Contact": ("contacts", "contact_id", "name, title, email, left_on, origin"),
    "Product": ("products", "product_id", "name"),
    "Release": ("releases", "release_id", "name, is_released, release_date"),
    "Issue": ("issues", "issue_key", "kind, summary, priority, status, is_done, created_at, origin"),
    "Opportunity": (
        "opportunities",
        "opportunity_id",
        "name, kind, stage, close_date, first_close_date, times_moved, forecast_category, next_step, is_open, "
        "is_won, origin",
    ),
    "Price": ("prices", "opportunity_id", "amount, currency"),
    "Forecast": ("forecasts", "forecast_id", "quarter, kind, amount, currency, submitted_at, is_latest"),
    "Contract": (
        "contracts",
        "contract_id",
        "signed_on, starts_on, ends_on, notice_days, last_notice_day, renewal_months, uplift_cap_pct, "
        "p1_response_hours, annual_fee, currency, amendments",
    ),
    "Case": (
        "cases",
        "number",
        "subject, priority, state, team, release, opened_at, responded_at, resolved_at, is_open, "
        "response_hours, origin",
    ),
    "LateAnswer": ("late_answers", "number", "opened_at, allowed_hours, response_hours, is_waiting"),
    "Commitment": (
        "commitments", "commitment_id", "feature, due_on, made_on, made_by, status, delivery_on, is_current, quote",
    ),
    "Document": ("documents", "document_id", "title, kind, happened_at, author, url, by_ocr, confidence"),
    "RiskSignal": ("risk_signals", "signal_id", "kind, points, text, since"),
}  # fmt: skip

# type: (start label, end label, query for start_id, end_id and readers)
EDGES = (
    ("PART_OF", "Customer", "Customer", "SELECT customer_id, parent_id, readers FROM gold_customers"),
    (
        "OWNS", "Person", "Customer",
        "SELECT p.person_id, c.customer_id, c.readers "
        "FROM gold_customers c JOIN gold_staff p ON p.email = c.owner_email",
    ),
    (
        "LOOKS_AFTER", "Person", "Customer",
        "SELECT p.person_id, c.customer_id, c.readers "
        "FROM gold_customers c JOIN gold_staff p ON p.email = c.manager_email",
    ),
    ("WORKS_AT", "Contact", "Customer", "SELECT contact_id, customer_id, readers FROM gold_contacts"),
    ("OF_PRODUCT", "Release", "Product", "SELECT release_id, product_id, readers FROM gold_releases"),
    ("ABOUT", "Issue", "Product", "SELECT issue_key, product_id, readers FROM gold_issues"),
    ("FIXED_IN", "Issue", "Release", "SELECT issue_key, release_id, readers FROM gold_issues"),
    ("WANTED_BY", "Issue", "Customer", "SELECT issue_key, customer_id, readers FROM gold_issue_customers"),
    ("FOR_CUSTOMER", "Opportunity", "Customer", "SELECT opportunity_id, customer_id, readers FROM gold_opportunities"),
    ("PRICED_AT", "Opportunity", "Price", "SELECT opportunity_id, opportunity_id, readers FROM gold_prices"),
    ("SUBMITTED_BY", "Forecast", "Person", "SELECT forecast_id, person_id, readers FROM gold_forecasts"),
    ("WITH_CUSTOMER", "Contract", "Customer", "SELECT contract_id, customer_id, readers FROM gold_contracts"),
    (
        "COVERS", "Contract", "Product",
        "SELECT c.contract_id, p.product_id, c.readers "
        "FROM (SELECT contract_id, explode(products) AS name, readers FROM gold_contracts) c "
        "JOIN gold_products p ON p.name = c.name",
    ),
    ("WRITTEN_IN", "Contract", "Document", "SELECT contract_id, explode(documents), readers FROM gold_contracts"),
    ("RAISED_BY", "Case", "Customer", "SELECT number, customer_id, readers FROM gold_cases"),
    ("CONCERNS", "Case", "Product", "SELECT number, product_id, readers FROM gold_cases"),
    ("CAUSED_BY", "Case", "Issue", "SELECT number, issue_key, readers FROM gold_case_issues"),
    ("TO_CASE", "LateAnswer", "Case", "SELECT number, number, readers FROM gold_late_answers"),
    ("BREACHES", "LateAnswer", "Contract", "SELECT number, contract_id, readers FROM gold_late_answers"),
    ("MADE_TO", "Commitment", "Customer", "SELECT commitment_id, customer_id, readers FROM gold_commitments"),
    ("DELIVERED_BY", "Commitment", "Issue", "SELECT commitment_id, issue_key, readers FROM gold_commitments"),
    ("RECORDED_IN", "Commitment", "Document", "SELECT commitment_id, document_id, readers FROM gold_commitments"),
    ("REPLACES", "Commitment", "Commitment", "SELECT commitment_id, replaces, readers FROM gold_commitments"),
    ("ABOUT_CUSTOMER", "Document", "Customer", "SELECT document_id, customer_id, readers FROM gold_documents"),
    ("THREATENS", "RiskSignal", "Customer", "SELECT signal_id, customer_id, readers FROM gold_risk_signals"),
    *(
        (
            "BASED_ON", "RiskSignal", label,
            f"SELECT signal_id, source_id, readers FROM gold_risk_signals WHERE source_label = '{label}'",
        )
        for label in ("Opportunity", "Case", "Commitment", "Document", "Contact", "Contract")
    ),
)  # fmt: skip


# Moments without fractions of a second, so that they sort and compare as text.
JSON_OPTIONS = """map('ignoreNullFields', 'true', 'timestampFormat', "yyyy-MM-dd'T'HH:mm:ssX")"""


def nodes_query() -> str:
    parts = [
        f"SELECT '{label}' AS label, CAST({key} AS STRING) AS id, "
        f"to_json(named_struct({_fields(properties)}), {JSON_OPTIONS}) AS properties, readers "
        f"FROM gold_{table}"
        for label, (table, key, properties) in NODES.items()
    ]
    return "\nUNION ALL\n".join(parts)


def _fields(properties: str) -> str:
    return ", ".join(f"'{name}', {name}" for name in properties.split(", "))


def edges_query() -> str:
    """An edge without an end is no edge: a customer without a parent, a case without a product."""
    parts = [
        f"SELECT '{kind}' AS type, '{start}' AS start_label, start_id, '{end}' AS end_label, end_id, readers "
        f"FROM ({query}) AS edge(start_id, end_id, readers) WHERE start_id IS NOT NULL AND end_id IS NOT NULL"
        for kind, start, end, query in EDGES
    ]
    return "\nUNION ALL\n".join(parts)
