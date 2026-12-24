"""Salesforce's REST API: sign-in, and SOQL over the objects the connector reads."""

import re
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Header, Request

from larkmoor.apis import tokens
from larkmoor.apis.office import CLIENT_ID, CLIENT_SECRET, Office, Refused, page_of
from larkmoor.world.model import SALES_GROUP, Account, Customer, Group, Opportunity, Staff
from larkmoor.world.seeded import salesforce_id

VERSION = "v66.0"
PAGE = 200
AUDIENCE = "salesforce"
Row = dict[str, Any]
SOQL = re.compile(
    r"SELECT (?P<fields>[\w, ]+?) FROM (?P<object>\w+)"
    r"(?: WHERE (?P<where>.+?))?(?: ORDER BY (?P<order>[\w, ]+))?",
)
CONDITION = re.compile(r"(?P<field>\w+) (?P<operator>>=|<=|>|<|=) (?P<value>\S+)")


def user_id(person: Staff) -> str:
    return salesforce_id("005", person.oid)


def queue_id(group: Group) -> str:
    return salesforce_id("00G", group)


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def error(status: int, code: str, message: str) -> Refused:
    return Refused(status, [{"message": message, "errorCode": code}])


class Objects:
    """The rows of each object as they are at the office's time."""

    def __init__(self, office: Office) -> None:
        self.office = office
        self.tables: dict[str, Callable[[], Iterator[Row]]] = {
            "User": self.users,
            "Group": self.groups,
            "Account": self.accounts,
            "Contact": self.contacts,
            "Opportunity": self.opportunities,
            "OpportunityHistory": self.opportunity_history,
            "OpportunityShare": self.opportunity_shares,
        }

    def users(self) -> Iterator[Row]:
        for person in self.office.world.staff:
            yield {
                "Id": user_id(person),
                "Name": person.name,
                "Email": person.email,
                "FederationIdentifier": person.email,
                "Title": person.title,
                "IsActive": True,
                "SystemModstamp": stamp(self.office.world.starts_at),
            }

    def groups(self) -> Iterator[Row]:
        for group in Group:
            yield {"Id": queue_id(group), "Name": group.value, "Type": "Regular"}

    def accounts(self) -> Iterator[Row]:
        for key, created, version in self.office.visible(self.office.world.accounts):
            account = version.value
            assert account is not None
            yield {
                "Id": key,
                "Name": account.name,
                "AccountNumber": account.number,
                "Website": account.website,
                "BillingCountry": account.customer.country,
                "Type": f"Tier {account.customer.tier}",
                "OwnerId": user_id(account.customer.owner),
                "Success_Manager__c": user_id(account.customer.success_manager),
                "ParentId": self._parent(account),
                "IsDeleted": False,
                "CreatedDate": stamp(created),
                "SystemModstamp": stamp(version.at),
            }

    def _parent(self, account: Account) -> str | None:
        parent = account.customer.parent_key
        return self._account_ids().get(parent) if parent else None

    def _account_ids(self) -> dict[str, str]:
        ids: dict[str, str] = {}
        for key, _, version in self.office.visible(self.office.world.accounts):
            if version.value:
                ids.setdefault(version.value.customer.key, key)
        return ids

    def contacts(self) -> Iterator[Row]:
        ids = self._account_ids()
        for key, created, version in self.office.visible(self.office.world.contacts):
            contact = version.value
            assert contact is not None
            yield {
                "Id": salesforce_id("003", self.office.world.seed, key),
                "AccountId": ids.get(contact.customer.key),
                "FirstName": contact.first,
                "LastName": contact.last,
                "Email": contact.email,
                "Title": contact.title,
                "Description": f"Left the company on {contact.left_on}" if contact.left_on else None,
                "IsDeleted": False,
                "CreatedDate": stamp(created),
                "SystemModstamp": stamp(version.at),
            }

    def opportunities(self) -> Iterator[Row]:
        ids = self._account_ids()
        for timeline in self.office.world.opportunities:
            version = timeline.at(self.office.now)
            if version is None:
                continue
            # A deleted record stays in the recycle bin with its last values.
            deal = version.value or timeline.versions[0].value
            assert deal is not None
            yield {
                "Id": deal.sf_id,
                "Name": deal.name,
                "AccountId": ids.get(deal.customer.key),
                "Type": deal.kind,
                "StageName": deal.stage,
                "Amount": float(deal.amount),
                "CurrencyIsoCode": deal.currency,
                "CloseDate": deal.close_date.isoformat(),
                "ForecastCategoryName": deal.forecast_category,
                "NextStep": deal.next_step,
                "OwnerId": user_id(deal.owner),
                "IsClosed": deal.stage.startswith("Closed"),
                "IsWon": deal.stage == "Closed Won",
                "IsDeleted": version.value is None,
                "CreatedDate": stamp(timeline.created_at),
                "SystemModstamp": stamp(version.at),
            }

    def opportunity_history(self) -> Iterator[Row]:
        """One row for each change of stage, amount or close date, as the standard object has it."""
        for timeline in self.office.world.opportunities:
            for number, version in enumerate(timeline.versions):
                deal = version.value
                if deal is None or version.at > self.office.now:
                    continue
                yield {
                    "Id": salesforce_id("008", deal.sf_id, number),
                    "OpportunityId": deal.sf_id,
                    "StageName": deal.stage,
                    "CloseDate": deal.close_date.isoformat(),
                    "ForecastCategory": deal.forecast_category,
                    "Amount": float(deal.amount),
                    "IsDeleted": False,
                    "CreatedDate": stamp(version.at),
                    "SystemModstamp": stamp(version.at),
                }

    def opportunity_shares(self) -> Iterator[Row]:
        for _, created, version in self.office.visible(self.office.world.opportunities):
            deal = version.value
            if deal is None:
                continue
            for holder, cause in self._holders(deal, deal.customer):
                yield {
                    "Id": salesforce_id("00t", deal.sf_id, holder),
                    "OpportunityId": deal.sf_id,
                    "UserOrGroupId": holder,
                    "OpportunityAccessLevel": "All" if cause == "Owner" else "Read",
                    "RowCause": cause,
                    "LastModifiedDate": stamp(created),
                }

    def _holders(self, deal: Opportunity, customer: Customer) -> list[tuple[str, str]]:
        groups = (SALES_GROUP[customer.territory], Group.SUCCESS, Group.REVENUE)
        return [(user_id(deal.owner), "Owner"), *((queue_id(group), "Rule") for group in groups)]


def run_soql(objects: Objects, text: str) -> list[Row]:
    query = SOQL.fullmatch(" ".join(text.split()))
    if not query:
        raise error(400, "MALFORMED_QUERY", f"unexpected token: {text[:80]}")
    table = objects.tables.get(query["object"])
    if table is None:
        raise error(400, "INVALID_TYPE", f"sObject type '{query['object']}' is not supported.")
    rows = list(table())
    fields = [name.strip() for name in query["fields"].split(",")]
    order = [name.strip() for name in (query["order"] or "Id").split(",")]
    used = {*fields, *order}
    conditions = [CONDITION.fullmatch(part) for part in (query["where"] or "").split(" AND ") if part]
    for condition in conditions:
        if condition is None:
            raise error(400, "MALFORMED_QUERY", f"unexpected token: {query['where']}")
        used.add(condition["field"])
    unknown = used - set(rows[0]) if rows else set()
    if unknown:
        raise error(400, "INVALID_FIELD", f"No such column '{min(unknown)}' on entity '{query['object']}'.")
    kept = [row for row in rows if all(c and _holds(row, c) for c in conditions)]
    kept.sort(key=lambda row: tuple(str(row[name]) for name in order))
    return [{"attributes": {"type": query["object"]}, **{name: row[name] for name in fields}} for row in kept]


def _holds(row: Row, condition: re.Match[str]) -> bool:
    actual, wanted = _comparable(row[condition["field"]]), _comparable(condition["value"].strip("'"))
    if actual is None or type(actual) is not type(wanted):
        return False
    order = {">=": actual >= wanted, "<=": actual <= wanted, ">": actual > wanted, "<": actual < wanted}  # type: ignore[operator]
    return order.get(condition["operator"], actual == wanted)


def _comparable(value: object) -> datetime | date | str | None:
    if not isinstance(value, str):
        return None if value is None else str(value).upper()
    for parse in (datetime.fromisoformat, date.fromisoformat):
        try:
            return parse(value)
        except ValueError:
            continue
    return value


def router(office: Office) -> APIRouter:
    api = APIRouter(prefix="/salesforce", dependencies=[Depends(office.disturb)])
    objects = Objects(office)
    # A query keeps its result until it is read to the end, as Salesforce's cursors do.
    cursors: dict[str, list[Row]] = {}

    def signed_in(authorization: Annotated[str | None, Header()] = None) -> None:
        body = [{"message": "Session expired or invalid", "errorCode": "INVALID_SESSION_ID"}]
        tokens.require(authorization, AUDIENCE, office.now, body)

    @api.post("/services/oauth2/token")
    def sign_in(
        request: Request,
        grant_type: Annotated[str, Form()],
        client_id: Annotated[str, Form()],
        client_secret: Annotated[str, Form()],
    ) -> Row:
        if grant_type != "client_credentials" or (client_id, client_secret) != (CLIENT_ID, CLIENT_SECRET):
            raise Refused(400, {"error": "invalid_client", "error_description": "invalid client credentials"})
        return {
            "access_token": tokens.issue(AUDIENCE, office.now),
            "instance_url": f"{str(request.base_url).rstrip('/')}/salesforce",
            "token_type": "Bearer",
            "issued_at": str(int(office.now.timestamp() * 1000)),
        }

    def answer(cursor: str, start: int) -> Row:
        rows = cursors[cursor]
        page, following = page_of(rows, start, PAGE)
        body: Row = {"totalSize": len(rows), "done": following is None, "records": page}
        if following is not None:
            body["nextRecordsUrl"] = f"/services/data/{VERSION}/query/{cursor}-{following}"
        return body

    @api.get(f"/services/data/{VERSION}/queryAll", dependencies=[Depends(signed_in)])
    def query_all(q: str) -> Row:
        cursor = salesforce_id("01g", q, office.now)
        cursors[cursor] = run_soql(objects, q)
        return answer(cursor, 0)

    @api.get(f"/services/data/{VERSION}/query/{{locator}}", dependencies=[Depends(signed_in)])
    def more(locator: str) -> Row:
        cursor, _, start = locator.rpartition("-")
        if cursor not in cursors or not start.isdigit():
            raise error(400, "INVALID_QUERY_LOCATOR", "invalid query locator")
        return answer(cursor, int(start))

    return api
