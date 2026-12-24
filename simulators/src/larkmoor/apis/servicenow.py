"""ServiceNow's Table API. Every value is text, and every field comes twice: stored and displayed."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Header, Query, Response

from larkmoor.apis import tokens
from larkmoor.apis.office import CLIENT_ID, CLIENT_SECRET, TOKEN_SECONDS, Office, Refused, page_of
from larkmoor.world import names
from larkmoor.world.model import Company, Group
from larkmoor.world.seeded import sys_id

AUDIENCE = "servicenow"
Cell = dict[str, str]
Row = dict[str, Cell]
CASE_STATE = {"New": "1", "Open": "10", "Awaiting Info": "18", "Resolved": "6", "Closed": "3"}
PRIORITY = {1: "1 - Critical", 2: "2 - High", 3: "3 - Moderate", 4: "4 - Low"}
TERM = re.compile(r"(?P<field>\w+)(?P<operator>>=|<=|>|<|=)(?P<value>.*)")


def cell(value: object, display: str | None = None) -> Cell:
    text = "" if value is None else str(value)
    return {"value": text, "display_value": text if display is None else display}


def time_cell(moment: datetime | None) -> Cell:
    return cell(moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S") if moment else None)


def group_id(group: Group) -> str:
    return sys_id("group", group)


class Tables:
    def __init__(self, office: Office) -> None:
        self.office = office
        self.rows: dict[str, Callable[[], list[Row]]] = {
            "customer_account": self.accounts,
            "sn_customerservice_case": self.cases,
            "sys_user_group": self.groups,
        }

    def groups(self) -> list[Row]:
        started = self.office.world.starts_at
        return [
            {"sys_id": cell(group_id(g)), "name": cell(g.value), "sys_updated_on": time_cell(started)} for g in Group
        ]

    def accounts(self) -> list[Row]:
        rows = []
        for key, created, version in self.office.visible(self.office.world.companies):
            company = version.value
            assert company is not None
            rows.append(
                {
                    "sys_id": cell(key),
                    "number": cell(company.number),
                    "name": cell(company.name),
                    "website": cell(company.website),
                    "country": cell(company.customer.country),
                    "sys_created_on": time_cell(created),
                    "sys_updated_on": time_cell(version.at),
                }
            )
        return rows

    def _companies(self) -> dict[str, Company]:
        found = {}
        for _, _, version in self.office.visible(self.office.world.companies):
            if version.value:
                found[version.value.customer.key] = version.value
        return found

    def cases(self) -> list[Row]:
        companies = self._companies()
        rows = []
        for key, created, version in self.office.visible(self.office.world.cases):
            case = version.value
            assert case is not None
            company = companies[case.customer.key]
            rows.append(
                {
                    "sys_id": cell(sys_id("case", self.office.world.seed, key)),
                    "number": cell(case.number),
                    "account": cell(company.sys_id, company.name),
                    "contact": cell(sys_id("contact", case.contact.key), case.contact.name),
                    "short_description": cell(case.subject),
                    "description": cell(case.description),
                    "product": cell(sys_id("product", case.product), names.PRODUCTS[case.product]),
                    "u_release": cell(case.release),
                    "priority": cell(case.priority, PRIORITY[case.priority]),
                    "state": cell(CASE_STATE[case.state], case.state),
                    "assignment_group": cell(group_id(case.group), case.group.value),
                    "correlation_id": cell(case.issue_key),
                    "opened_at": time_cell(case.opened_at),
                    "first_response_time": time_cell(case.responded_at),
                    "resolved_at": time_cell(case.resolved_at),
                    "sys_created_on": time_cell(created),
                    "sys_updated_on": time_cell(version.at),
                }
            )
        return rows


def run_query(rows: list[Row], query: str) -> list[Row]:
    """``^`` joins terms, ``^NQ`` starts an alternative, ``^ORDERBY`` sorts."""
    order: list[str] = []
    alternatives: list[list[re.Match[str]]] = []
    for part in query.split("^NQ"):
        terms = []
        for term in filter(None, part.split("^")):
            if term.startswith("ORDERBY"):
                order.append(term.removeprefix("ORDERBY"))
                continue
            parsed = TERM.fullmatch(term)
            if not parsed or (rows and parsed["field"] not in rows[0]):
                raise Refused(400, {"error": {"message": "Invalid query", "detail": term}, "status": "failure"})
            terms.append(parsed)
        alternatives.append(terms)
    kept = [row for row in rows if any(all(_holds(row, term) for term in terms) for terms in alternatives)]
    return sorted(kept, key=lambda row: tuple(row[name]["value"] for name in order))


def _holds(row: Row, term: re.Match[str]) -> bool:
    actual, wanted = row[term["field"]]["value"], term["value"]
    order = {">=": actual >= wanted, "<=": actual <= wanted, ">": actual > wanted, "<": actual < wanted}
    return order.get(term["operator"], actual == wanted)


def router(office: Office) -> APIRouter:
    api = APIRouter(prefix="/servicenow", dependencies=[Depends(office.disturb)])
    tables = Tables(office)

    def signed_in(authorization: Annotated[str | None, Header()] = None) -> None:
        error = {"message": "User is not authenticated", "detail": "Required to provide Auth information"}
        tokens.require(authorization, AUDIENCE, office.now, {"error": error, "status": "failure"})

    @api.post("/oauth_token.do")
    def sign_in(
        grant_type: Annotated[str, Form()],
        client_id: Annotated[str, Form()],
        client_secret: Annotated[str, Form()],
    ) -> dict[str, Any]:
        if grant_type != "client_credentials" or (client_id, client_secret) != (CLIENT_ID, CLIENT_SECRET):
            raise Refused(401, {"error": "server_error", "error_description": "access_denied"})
        token = tokens.issue(AUDIENCE, office.now)
        return {"access_token": token, "token_type": "Bearer", "expires_in": TOKEN_SECONDS}

    @api.get("/api/now/table/{table}", dependencies=[Depends(signed_in)])
    def read(
        response: Response,
        table: str,
        sysparm_query: str = "",
        sysparm_limit: Annotated[int, Query(ge=1, le=10_000)] = 10_000,
        sysparm_offset: Annotated[int, Query(ge=0)] = 0,
        sysparm_fields: str = "",
        sysparm_display_value: str = "false",
    ) -> dict[str, list[dict[str, Any]]]:
        if table not in tables.rows:
            raise Refused(400, {"error": {"message": f"Invalid table {table}"}, "status": "failure"})
        rows = run_query(tables.rows[table](), sysparm_query)
        response.headers["X-Total-Count"] = str(len(rows))
        page, _ = page_of(rows, sysparm_offset, sysparm_limit)
        wanted = sysparm_fields.split(",") if sysparm_fields else None
        shaped = [_shape(row, wanted, sysparm_display_value) for row in page]
        return {"result": shaped}

    return api


def _shape(row: Row, wanted: list[str] | None, display: str) -> dict[str, Any]:
    chosen = {name: value for name, value in row.items() if wanted is None or name in wanted}
    if display == "all":
        return dict(chosen)
    key = "display_value" if display == "true" else "value"
    return {name: value[key] for name, value in chosen.items()}
