"""Salesforce: accounts, contacts, opportunities and who shares them.

Changes are found by ``SystemModstamp``. A transaction can commit a few minutes after the stamp it
carries, so each run looks back over the end of the one before."""

from collections import defaultdict
from collections.abc import Iterator, Mapping
from datetime import datetime, timedelta
from typing import Any

from customer_graph.core.directory import AccessRules, Directory
from customer_graph.core.records import Record, System, access_entry
from customer_graph.sources.http import Api, SourceError
from customer_graph.sources.source import Cursor

VERSION = "v66.0"
OVERLAP = timedelta(minutes=10)
EVERYBODY = "all-staff"
OBJECTS = {
    "account": (
        "Account",
        "Id, Name, AccountNumber, Website, BillingCountry, Type, OwnerId, Success_Manager__c, ParentId, "
        "IsDeleted, CreatedDate, SystemModstamp",
    ),
    "contact": (
        "Contact",
        "Id, AccountId, FirstName, LastName, Email, Title, Description, IsDeleted, CreatedDate, SystemModstamp",
    ),
    "opportunity": (
        "Opportunity",
        "Id, Name, AccountId, Type, StageName, Amount, CurrencyIsoCode, CloseDate, ForecastCategoryName, "
        "NextStep, OwnerId, IsClosed, IsWon, IsDeleted, CreatedDate, SystemModstamp",
    ),
    # Former amounts are not asked for: nothing here needs them.
    "opportunity_version": (
        "OpportunityHistory",
        "Id, OpportunityId, StageName, CloseDate, ForecastCategory, IsDeleted, CreatedDate, SystemModstamp",
    ),
}


class Salesforce:
    system = System.SALESFORCE

    def __init__(self, api: Api, directory: Directory, rules: AccessRules) -> None:
        self._api = api
        self._directory = directory
        self._rules = rules
        self._cursor: Cursor = {}

    def next_cursor(self) -> Cursor:
        return dict(self._cursor)

    def fetch(self, cursor: Mapping[str, str], now: datetime) -> Iterator[Record]:
        self._cursor = dict(cursor)
        users = self._users()
        for entity in OBJECTS:
            for row in self._changed(entity, cursor.get(entity)):
                yield self._record(entity, row, users)
        everybody = self._directory.group_ids([self._rules.all_staff])
        yield access_entry(self.system, EVERYBODY, everybody, now)
        yield from self._opportunity_access(users, now)

    def _users(self) -> dict[str, dict[str, Any]]:
        rows = self._query("SELECT Id, Name, Email, Title, IsActive FROM User ORDER BY Id")
        return {row["Id"]: row for row in rows}

    def _changed(self, entity: str, since: str | None) -> Iterator[dict[str, Any]]:
        name, fields = OBJECTS[entity]
        where = ""
        if since:
            start = datetime.fromisoformat(since) - OVERLAP
            where = f" WHERE SystemModstamp >= {start:%Y-%m-%dT%H:%M:%SZ}"
        latest = since or ""
        # The names come from OBJECTS above and the time was parsed, so nothing foreign is in here.
        soql = f"SELECT {fields} FROM {name}{where} ORDER BY SystemModstamp, Id"  # noqa: S608
        for row in self._query(soql):
            latest = max(latest, row["SystemModstamp"])
            yield row
        if latest:
            self._cursor[entity] = latest

    def _record(self, entity: str, row: dict[str, Any], users: dict[str, dict[str, Any]]) -> Record:
        body = {key: value for key, value in row.items() if key != "attributes"}
        for role, field in (("Owner", "OwnerId"), ("SuccessManager", "Success_Manager__c")):
            person = users.get(str(row.get(field)))
            if person:
                body[f"{role}Email"], body[f"{role}Name"] = person["Email"], person["Name"]
        # Everybody may know who the customers are; a deal is shared with some.
        deal = {"opportunity": "Id", "opportunity_version": "OpportunityId"}.get(entity)
        return Record(
            system=self.system,
            entity=entity,
            key=row["Id"],
            changed_at=datetime.fromisoformat(row["SystemModstamp"]),
            access=f"opportunity/{row[deal]}" if deal else EVERYBODY,
            body=body,
            deleted=row["IsDeleted"],
        )

    def _opportunity_access(self, users: dict[str, dict[str, Any]], now: datetime) -> Iterator[Record]:
        """All shares, every time: Salesforce keeps no trace of a share that was removed. A deal
        without any gets an empty entry, or the readers it had before would stay."""
        groups = {row["Id"]: row["Name"] for row in self._query("SELECT Id, Name FROM Group ORDER BY Id")}
        readers: dict[str, set[str]] = defaultdict(set)
        may_see_prices: dict[str, set[str]] = defaultdict(set)
        price_groups = self._directory.group_ids(self._rules.price_groups)
        price_people = self._directory.people_in(self._rules.price_groups)
        shares = "SELECT OpportunityId, UserOrGroupId FROM OpportunityShare ORDER BY OpportunityId, Id"
        for row in self._query(shares):
            holder = row["UserOrGroupId"]
            if holder in groups:
                reader = self._directory.group(groups[holder])
            else:
                reader = self._directory.user(users[holder]["Email"]) if holder in users else None
            if reader is None:
                continue
            readers[row["OpportunityId"]].add(reader)
            if reader in price_groups or reader in price_people:
                may_see_prices[row["OpportunityId"]].add(reader)
        for row in self._query("SELECT Id FROM Opportunity ORDER BY Id"):
            key = row["Id"]
            yield access_entry(self.system, f"opportunity/{key}", readers[key], now)
            yield access_entry(self.system, f"price/{key}", may_see_prices[key], now)

    def _query(self, soql: str) -> Iterator[dict[str, Any]]:
        answer = self._api.get_json(f"/services/data/{VERSION}/queryAll", {"q": soql})
        while True:
            try:
                yield from answer["records"]
                if answer["done"]:
                    return
                following = answer["nextRecordsUrl"]
            except (KeyError, TypeError) as e:
                raise SourceError(f"Salesforce answered a query without {e}") from e
            answer = self._api.get_json(following)
