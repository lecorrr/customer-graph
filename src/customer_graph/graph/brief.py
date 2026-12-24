"""What one should know about a customer before a meeting. Plain queries, no model."""

from collections.abc import Mapping

from customer_graph.core.cypher import literal
from customer_graph.graph.personal import PersonalGraph, Rows

# {customer} is replaced by the customer's id.
SECTIONS: Mapping[str, str] = {
    "customer": """
        MATCH (c:Customer {id: {customer}})
        OPTIONAL MATCH (o:Person)-[:OWNS]->(c)
        OPTIONAL MATCH (m:Person)-[:LOOKS_AFTER]->(c)
        OPTIONAL MATCH (c)-[:PART_OF]->(p:Customer)
        RETURN c.id AS id, c.name AS name, c.country AS country, c.tier AS tier, c.customer_since AS customer_since,
               o.name AS account_executive, m.name AS success_manager, p.name AS parent_company""",
    "contract": """
        MATCH (k:Contract)-[:WITH_CUSTOMER]->(c:Customer {id: {customer}})
        RETURN k.id AS contract, k.ends_on AS ends_on, k.notice_days AS notice_days,
               k.last_notice_day AS last_notice_day, k.renewal_months AS renewal_months,
               k.uplift_cap_pct AS uplift_cap_pct, k.p1_response_hours AS p1_response_hours,
               k.annual_fee AS annual_fee, k.currency AS currency, k.amendments AS amendments""",
    "open_deals": """
        MATCH (o:Opportunity)-[:FOR_CUSTOMER]->(c:Customer {id: {customer}}) WHERE o.is_open
        OPTIONAL MATCH (o)-[:PRICED_AT]->(p:Price)
        RETURN o.id AS opportunity, o.name AS name, o.kind AS kind, o.stage AS stage, o.close_date AS close_date,
               o.times_moved AS times_moved, o.next_step AS next_step, p.amount AS amount, p.currency AS currency
        ORDER BY close_date""",
    "risk_signals": """
        MATCH (r:RiskSignal)-[:THREATENS]->(c:Customer {id: {customer}})
        RETURN r.id AS signal, r.kind AS kind, r.points AS points, r.text AS text, r.since AS since
        ORDER BY points DESC, since DESC""",
    "open_promises": """
        MATCH (p:Commitment)-[:MADE_TO]->(c:Customer {id: {customer}}) WHERE p.is_current AND p.status <> 'kept'
        OPTIONAL MATCH (p)-[:DELIVERED_BY]->(i:Issue)
        RETURN p.id AS promise, p.feature AS feature, p.due_on AS due_on, p.status AS status,
               p.delivery_on AS delivery_on, p.made_by AS made_by, p.made_on AS made_on, i.id AS issue
        ORDER BY due_on""",
    "open_cases": """
        MATCH (k:Case)-[:RAISED_BY]->(c:Customer {id: {customer}}) WHERE k.is_open
        OPTIONAL MATCH (k)-[:CAUSED_BY]->(i:Issue)
        OPTIONAL MATCH (i)-[:FIXED_IN]->(r:Release)
        RETURN k.id AS case, k.subject AS subject, k.priority AS priority, k.state AS state, k.opened_at AS opened_at,
               i.id AS defect, i.status AS defect_status, r.name AS fixed_in, r.release_date AS fix_release_date
        ORDER BY priority, opened_at LIMIT 15""",
    "contacts": """
        MATCH (p:Contact)-[:WORKS_AT]->(c:Customer {id: {customer}})
        RETURN p.id AS contact, p.name AS name, p.title AS title, p.email AS email, p.left_on AS left_on
        ORDER BY left_on, name""",
    "last_mails": """
        MATCH (d:Document)-[:ABOUT_CUSTOMER]->(c:Customer {id: {customer}}) WHERE d.kind = 'e-mail'
        RETURN d.id AS document, d.title AS subject, d.author AS author, d.happened_at AS sent_at
        ORDER BY sent_at DESC LIMIT 5""",
}


class UnknownCustomer(LookupError):
    """No such customer, or none this person may see. Which of the two is not said."""


def customer_brief(graph: PersonalGraph, customer_id: str) -> dict[str, Rows]:
    """Every section, also the empty ones. An empty section can mean that there is nothing, or
    nothing for this person."""
    who = literal(customer_id)
    brief = {name: graph.ask(query.replace("{customer}", who)) for name, query in SECTIONS.items()}
    if not brief["customer"].values:
        raise UnknownCustomer(f"there is no customer {customer_id}")
    return brief
