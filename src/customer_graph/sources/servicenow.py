"""ServiceNow: the support desk's customers and cases.

Pages are cut by the last row seen, not by a row number: a case that changes while we read moves
to the end of the list, and counting rows would then skip its neighbour."""

from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from typing import Any

from customer_graph.core.directory import AccessRules, Directory
from customer_graph.core.records import Record, System, access_entry, present_keys
from customer_graph.sources.http import Api
from customer_graph.sources.source import Cursor

PAGE = 200
EVERYBODY = "all-staff"
CASES = "sn_customerservice_case"
ACCOUNTS = "customer_account"
FIELDS = {
    ACCOUNTS: "sys_id,number,name,website,country,sys_created_on,sys_updated_on",
    CASES: "sys_id,number,account,contact,short_description,description,product,u_release,priority,state,"
    "assignment_group,correlation_id,opened_at,first_response_time,resolved_at,sys_created_on,sys_updated_on",
}
ENTITY = {ACCOUNTS: "account", CASES: "case"}
Row = dict[str, dict[str, str]]


class ServiceNow:
    system = System.SERVICENOW

    def __init__(self, api: Api, directory: Directory, rules: AccessRules) -> None:
        self._api = api
        self._directory = directory
        self._rules = rules
        self._cursor: Cursor = {}

    def next_cursor(self) -> Cursor:
        return dict(self._cursor)

    def fetch(self, cursor: Mapping[str, str], now: datetime) -> Iterator[Record]:
        self._cursor = dict(cursor)
        for table in (ACCOUNTS, CASES):
            since = cursor.get(table, "")
            for row in self._rows(table, FIELDS[table], since):
                since = max(since, row["sys_updated_on"]["value"])
                yield self._record(table, row)
            if since:
                self._cursor[table] = since
            keys = {row["sys_id"]["value"] for row in self._rows(table, "sys_id,sys_updated_on", "")}
            yield present_keys(self.system, ENTITY[table], keys, now)
        yield from self._access(now)

    def _record(self, table: str, row: Row) -> Record:
        changed = datetime.strptime(row["sys_updated_on"]["value"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        access = f"group/{row['assignment_group']['value']}" if table == CASES else EVERYBODY
        return Record(self.system, ENTITY[table], row["sys_id"]["value"], changed, access, row)

    def _rows(self, table: str, fields: str, since: str) -> Iterator[Row]:
        order = "^ORDERBYsys_updated_on^ORDERBYsys_id"
        # The last second is read again: another case may have changed in it after we looked.
        query = f"sys_updated_on>={since}" if since else ""
        while True:
            params = {
                "sysparm_query": query + order,
                "sysparm_fields": fields,
                "sysparm_display_value": "all",
                "sysparm_exclude_reference_link": "true",
                "sysparm_limit": str(PAGE),
            }
            page: list[Row] = self._api.get_json(f"/api/now/table/{table}", params)["result"]
            yield from page
            if len(page) < PAGE:
                return
            at, key = (page[-1][name]["value"] for name in ("sys_updated_on", "sys_id"))
            query = f"sys_updated_on>{at}^NQsys_updated_on={at}^sys_id>{key}"

    def _access(self, now: datetime) -> Iterator[Record]:
        yield access_entry(self.system, EVERYBODY, self._directory.group_ids([self._rules.all_staff]), now)
        for row in self._groups():
            allowed = self._rules.case_groups.get(row["name"], self._rules.case_groups.get("*", ()))
            readers = self._directory.group_ids(allowed)
            yield access_entry(self.system, f"group/{row['sys_id']}", readers, now)

    def _groups(self) -> list[dict[str, Any]]:
        params = {"sysparm_fields": "sys_id,name", "sysparm_query": "ORDERBYname"}
        groups: list[dict[str, Any]] = self._api.get_json("/api/now/table/sys_user_group", params)["result"]
        return groups
