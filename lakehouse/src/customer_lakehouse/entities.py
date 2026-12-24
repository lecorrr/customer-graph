"""What silver takes out of each kind of record.

``body`` is the schema of the JSON a system sent, ``columns`` the expressions that make typed
columns of it (``b`` is the parsed body). A record without a value in a ``required`` column goes to
quarantine. Casts never fail: a value that cannot be read becomes empty and is caught there."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Entity:
    system: str
    entity: str
    table: str
    body: str
    columns: dict[str, str]
    required: tuple[str, ...]


_CELL = "STRUCT<value: STRING, display_value: STRING>"
_PERSON = "STRUCT<emailAddress: STRUCT<name: STRING, address: STRING>>"


def _service_now(names: str) -> str:
    return ", ".join(f"{name} {_CELL}" for name in names.split())


ENTITIES = (
    Entity(
        "salesforce", "account", "accounts",
        body="Name STRING, AccountNumber STRING, Website STRING, BillingCountry STRING, Type STRING, "
        "OwnerEmail STRING, OwnerName STRING, SuccessManagerEmail STRING, SuccessManagerName STRING, "
        "ParentId STRING, CreatedDate STRING",
        columns={
            "name": "b.Name", "number": "b.AccountNumber", "website": "b.Website", "country": "b.BillingCountry",
            "tier": "try_cast(regexp_extract(b.Type, 'Tier ([0-9]+)', 1) AS INT)",
            "owner_email": "b.OwnerEmail", "owner_name": "b.OwnerName",
            "manager_email": "b.SuccessManagerEmail", "manager_name": "b.SuccessManagerName",
            "parent_id": "b.ParentId", "created_at": "try_cast(b.CreatedDate AS TIMESTAMP)",
        },
        required=("name", "created_at"),
    ),
    Entity(
        "salesforce", "contact", "contacts",
        body="AccountId STRING, FirstName STRING, LastName STRING, Email STRING, Title STRING, Description STRING",
        columns={
            "account_id": "b.AccountId", "name": "concat_ws(' ', b.FirstName, b.LastName)",
            "email": "lower(b.Email)", "title": "b.Title",
            "left_on": "try_cast(regexp_extract(b.Description, 'Left the company on ([0-9-]+)', 1) AS DATE)",
        },
        required=("account_id", "name"),
    ),
    Entity(
        "salesforce", "opportunity", "opportunities",
        body="Name STRING, AccountId STRING, Type STRING, StageName STRING, Amount DECIMAL(18,2), CurrencyIsoCode STRING, "
        "CloseDate STRING, ForecastCategoryName STRING, NextStep STRING, OwnerEmail STRING, OwnerName STRING, "
        "IsClosed BOOLEAN, IsWon BOOLEAN",
        columns={
            "name": "b.Name", "account_id": "b.AccountId", "kind": "b.Type", "stage": "b.StageName",
            "amount": "b.Amount", "currency": "b.CurrencyIsoCode",
            "close_date": "try_cast(b.CloseDate AS DATE)", "forecast_category": "b.ForecastCategoryName",
            "next_step": "b.NextStep", "owner_email": "b.OwnerEmail", "owner_name": "b.OwnerName",
            "is_closed": "b.IsClosed", "is_won": "b.IsWon",
        },
        required=("name", "account_id", "stage", "close_date", "is_closed", "is_won"),
    ),
    Entity(
        "salesforce", "opportunity_version", "opportunity_versions",
        body="OpportunityId STRING, StageName STRING, CloseDate STRING, ForecastCategory STRING, CreatedDate STRING",
        columns={
            "opportunity_id": "b.OpportunityId", "stage": "b.StageName",
            "close_date": "try_cast(b.CloseDate AS DATE)", "forecast_category": "b.ForecastCategory",
            "valid_from": "try_cast(b.CreatedDate AS TIMESTAMP)",
        },
        required=("opportunity_id", "stage", "close_date", "valid_from"),
    ),
    Entity(
        "clari", "forecast", "forecasts",
        body="fieldId STRING, timePeriodId STRING, forecastValue DECIMAL(18,2), currency STRING, updatedOn STRING, "
        "email STRING, name STRING",
        columns={
            "email": "lower(b.email)", "person": "b.name", "quarter": "b.timePeriodId", "kind": "b.fieldId",
            "amount": "b.forecastValue", "currency": "b.currency",
            "submitted_at": "try_cast(b.updatedOn AS TIMESTAMP)",
        },
        required=("email", "quarter", "kind", "amount", "submitted_at"),
    ),
    Entity(
        "jira", "issue", "issues",
        body="key STRING, summary STRING, description STRUCT<content: ARRAY<STRUCT<content: ARRAY<STRUCT<text: STRING>>>>>, "
        "issuetype STRUCT<name: STRING>, project STRUCT<key: STRING, name: STRING>, priority STRUCT<name: STRING>, "
        "status STRUCT<name: STRING, statusCategory: STRUCT<key: STRING>>, fixVersions ARRAY<STRUCT<id: STRING, name: STRING>>, "
        "labels ARRAY<STRING>, security STRUCT<id: STRING>, created STRING",
        columns={
            "summary": "b.summary",
            "description": "array_join(flatten(transform(b.description.content, p -> transform(p.content, t -> t.text))), '\n')",
            "kind": "b.issuetype.name", "product": "b.project.key", "product_name": "b.project.name",
            "priority": "b.priority.name", "status": "b.status.name",
            "is_done": "b.status.statusCategory.key = 'done'",
            "release": "get(b.fixVersions, 0).name", "labels": "coalesce(b.labels, array())",
            "is_restricted": "b.security IS NOT NULL", "created_at": "try_to_timestamp(b.created, \"yyyy-MM-dd'T'HH:mm:ss.SSSXX\")",
        },
        required=("summary", "kind", "product", "status", "is_done", "created_at"),
    ),
    Entity(
        "jira", "release", "releases",
        body="project STRING, name STRING, released BOOLEAN, releaseDate STRING",
        columns={
            "product": "b.project", "name": "b.name", "is_released": "b.released",
            "release_date": "try_cast(b.releaseDate AS DATE)",
        },
        required=("product", "name", "is_released"),
    ),
    Entity(
        "servicenow", "account", "support_accounts",
        body=_service_now("number name website country"),
        columns={
            "number": "b.number.value", "name": "b.name.value", "website": "nullif(b.website.value, '')",
            "country": "nullif(b.country.value, '')",
        },
        required=("number", "name"),
    ),
    Entity(
        "servicenow", "case", "support_cases",
        body=_service_now(
            "number account contact short_description description product u_release priority state assignment_group "
            "correlation_id opened_at first_response_time resolved_at"
        ),
        columns={
            "number": "b.number.value", "account_key": "b.account.value", "contact": "nullif(b.contact.display_value, '')",
            "subject": "b.short_description.value", "description": "b.description.value",
            "product_name": "b.product.display_value", "release": "nullif(b.u_release.value, '')",
            "priority": "try_cast(b.priority.value AS INT)", "state": "b.state.display_value",
            "team": "b.assignment_group.display_value", "issue_key": "nullif(b.correlation_id.value, '')",
            "opened_at": "try_cast(b.opened_at.value AS TIMESTAMP)",
            "responded_at": "try_cast(nullif(b.first_response_time.value, '') AS TIMESTAMP)",
            "resolved_at": "try_cast(nullif(b.resolved_at.value, '') AS TIMESTAMP)",
        },
        required=("number", "account_key", "subject", "priority", "state", "opened_at"),
    ),
    Entity(
        "microsoft", "person", "people",
        body="name STRING, email STRING, sign_in_name STRING, title STRING, groups ARRAY<STRING>",
        columns={
            "name": "b.name", "email": "lower(b.email)", "sign_in_name": "lower(b.sign_in_name)",
            "title": "b.title", "groups": "b.groups",
        },
        required=("name", "email", "sign_in_name", "groups"),
    ),
    Entity(
        "microsoft", "file", "files",
        body="name STRING, webUrl STRING, site STRING, content STRING, cTag STRING, lastModifiedDateTime STRING, "
        "lastModifiedBy STRUCT<user: STRUCT<id: STRING, displayName: STRING>>, parentReference STRUCT<path: STRING>, "
        "file STRUCT<mimeType: STRING>",
        columns={
            "name": "b.name", "url": "b.webUrl", "site": "b.site", "mime": "b.file.mimeType", "content": "b.content",
            "folder": "regexp_extract(b.parentReference.path, 'root:/?(.*)$', 1)",
            "author": "b.lastModifiedBy.user.displayName",
            "modified_at": "try_cast(b.lastModifiedDateTime AS TIMESTAMP)",
        },
        required=("name", "site", "mime", "modified_at"),
    ),
    Entity(
        "microsoft", "mail", "mails",
        body=f"internetMessageId STRING, conversationId STRING, subject STRING, `from` {_PERSON}, "
        f"toRecipients ARRAY<{_PERSON}>, ccRecipients ARRAY<{_PERSON}>, sentDateTime STRING, "
        "body STRUCT<contentType: STRING, content: STRING>, mailbox STRING",
        columns={
            "message_id": "b.internetMessageId", "conversation": "b.conversationId", "subject": "b.subject",
            "sender_name": "b.from.emailAddress.name", "sender_email": "lower(b.from.emailAddress.address)",
            "recipients": "transform(concat(b.toRecipients, b.ccRecipients), p -> lower(p.emailAddress.address))",
            "sent_at": "try_cast(b.sentDateTime AS TIMESTAMP)", "html": "b.body.content", "mailbox": "b.mailbox",
        },
        required=("message_id", "sender_email", "sent_at", "html", "mailbox"),
    ),
    Entity(
        "reading", "document", "document_texts",
        body="document STRING, version STRING, pages INT, characters INT, by_ocr BOOLEAN, confidence DOUBLE",
        columns={
            "document": "b.document", "version": "b.version", "pages": "b.pages", "characters": "b.characters",
            "by_ocr": "b.by_ocr", "confidence": "b.confidence",
        },
        required=("document", "version"),
    ),
    Entity(
        "reading", "passage", "passages",
        body="document STRING, version STRING, number INT, page INT, heading STRING, text STRING, confidence DOUBLE",
        columns={
            "document": "b.document", "version": "b.version", "number": "b.number", "page": "b.page",
            "heading": "b.heading", "text": "b.text", "confidence": "b.confidence",
        },
        required=("document", "version", "number", "text"),
    ),
    Entity(
        "reading", "terms", "contract_terms",
        body="document STRING, version STRING, contract STRING, party STRING, amendment INT, signed_on STRING, "
        "starts_on STRING, ends_on STRING, notice_days INT, renewal_months INT, uplift_cap_pct DECIMAL(5,2), "
        "p1_response_hours INT, annual_fee DECIMAL(18,2), currency STRING, products ARRAY<STRING>, found_by STRING, "
        "passages MAP<STRING, INT>",
        columns={
            "document": "b.document", "version": "b.version", "contract": "b.contract", "party": "b.party",
            "amendment": "coalesce(b.amendment, 0)", "signed_on": "try_cast(b.signed_on AS DATE)",
            "starts_on": "try_cast(b.starts_on AS DATE)", "ends_on": "try_cast(b.ends_on AS DATE)",
            "notice_days": "b.notice_days", "renewal_months": "b.renewal_months",
            "uplift_cap_pct": "b.uplift_cap_pct", "p1_response_hours": "b.p1_response_hours",
            "annual_fee": "b.annual_fee", "currency": "b.currency",
            "products": "b.products", "found_by": "b.found_by", "passages": "b.passages",
        },
        required=("document", "version", "contract", "signed_on"),
    ),
    Entity(
        "reading", "promise", "promises",
        body="document STRING, version STRING, passage INT, feature STRING, issue_key STRING, due_on STRING, "
        "quote STRING, found_by STRING",
        columns={
            "document": "b.document", "version": "b.version", "passage": "b.passage", "feature": "b.feature",
            "issue_key": "b.issue_key", "due_on": "try_cast(b.due_on AS DATE)", "quote": "b.quote",
            "found_by": "b.found_by",
        },
        required=("document", "version", "passage", "feature", "due_on", "quote"),
    ),
    Entity(
        "reading", "concern", "concerns",
        body="document STRING, version STRING, passage INT, kind STRING, quote STRING, found_by STRING",
        columns={
            "document": "b.document", "version": "b.version", "passage": "b.passage", "kind": "b.kind",
            "quote": "b.quote", "found_by": "b.found_by",
        },
        required=("document", "version", "passage", "kind", "quote"),
    ),
)  # fmt: skip
