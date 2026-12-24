"""Jira Cloud: features, defects and releases, with security levels and project permissions."""

from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from customer_graph.core.directory import Directory
from customer_graph.core.records import Record, System, access_entry, present_keys
from customer_graph.sources.http import Api
from customer_graph.sources.source import Cursor

FIELDS = "summary,description,issuetype,project,priority,status,resolution,fixVersions,labels,security,created,updated"
PAGE = "100"


class Jira:
    system = System.JIRA

    def __init__(self, api: Api, directory: Directory, projects: Sequence[str]) -> None:
        self._api = api
        self._directory = directory
        self._projects = tuple(projects)
        self._cursor: Cursor = {}

    def next_cursor(self) -> Cursor:
        return dict(self._cursor)

    def fetch(self, cursor: Mapping[str, str], now: datetime) -> Iterator[Record]:
        self._cursor = dict(cursor)
        yield from self._issues(cursor.get("updated"))
        yield from self._releases(now)
        yield from self._access(now)
        # Jira does not say what was deleted, so the keys that still exist are sent along.
        keys = {row["key"] for row in self._search(self._jql(None), "updated")}
        yield present_keys(self.system, "issue", keys, now)

    def _issues(self, since: str | None) -> Iterator[Record]:
        latest = datetime.fromisoformat(since) if since else None
        for row in self._search(self._jql(latest), FIELDS):
            fields = row["fields"]
            updated = datetime.fromisoformat(fields["updated"])
            latest = max(latest, updated) if latest else updated
            security = fields.get("security")
            access = f"level/{security['id']}" if security else f"project/{fields['project']['key']}"
            yield Record(self.system, "issue", row["key"], updated, access, {"key": row["key"], **fields})
        if latest:
            self._cursor["updated"] = latest.isoformat()

    def _jql(self, since: datetime | None) -> str:
        """JQL knows no seconds and reads times in the zone of the user who asks."""
        changed = ""
        if since:
            zone = ZoneInfo(self._api.get_json("/rest/api/3/myself")["timeZone"])
            changed = f' AND updated >= "{since.astimezone(zone):%Y/%m/%d %H:%M}"'
        return f"project in ({', '.join(self._projects)}){changed} ORDER BY updated ASC, key ASC"

    def _search(self, jql: str, fields: str) -> Iterator[dict[str, Any]]:
        params = {"jql": jql, "fields": fields, "maxResults": PAGE}
        while True:
            answer = self._api.get_json("/rest/api/3/search/jql", params)
            yield from answer["issues"]
            if answer.get("isLast", "nextPageToken" not in answer):
                return
            params["nextPageToken"] = answer["nextPageToken"]

    def _releases(self, now: datetime) -> Iterator[Record]:
        for project in self._projects:
            for row in self._api.get_json(f"/rest/api/3/project/{project}/versions"):
                body = {"project": project, **row}
                key = f"{project}/{row['id']}"
                yield Record(self.system, "release", key, now, f"project/{project}", body)

    def _access(self, now: datetime) -> Iterator[Record]:
        for project in self._projects:
            path = f"/rest/api/3/project/{project}/permissionscheme"
            scheme = self._api.get_json(path, {"expand": "permissions"})
            browse = [p["holder"] for p in scheme["permissions"] if p["permission"] == "BROWSE_PROJECTS"]
            yield access_entry(self.system, f"project/{project}", self._readers(browse), now)
        members: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for member in self._values("/rest/api/3/issuesecurityschemes/level/member"):
            members[member["issueSecurityLevelId"]].append(member["holder"])
        # A level that lost its last member gets an empty entry, or its old readers would stay.
        for level in self._values("/rest/api/3/issuesecurityschemes/level"):
            yield access_entry(self.system, f"level/{level['id']}", self._readers(members[level["id"]]), now)

    def _values(self, path: str) -> Iterator[dict[str, Any]]:
        start = 0
        while True:
            answer = self._api.get_json(path, {"startAt": str(start)})
            yield from answer["values"]
            start += len(answer["values"])
            if answer["isLast"] or not answer["values"]:
                return

    def _readers(self, holders: list[dict[str, Any]]) -> set[str]:
        """Only groups can be translated. A project role or a field of the issue gives nobody access."""
        return self._directory.group_ids(h["parameter"] for h in holders if h["type"] == "group")
