"""Jira Cloud's REST API, version 3: search, versions, and who may see what."""

import base64
import re
from datetime import datetime
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Query

from larkmoor.apis.office import CLIENT_ID, CLIENT_SECRET, Office, Refused, page_of
from larkmoor.world import names
from larkmoor.world.model import Group, Issue, Release, Version
from larkmoor.world.seeded import guid

Row = dict[str, Any]
# JQL reads and Jira writes times in the time zone of the signed-in user, to the minute.
ZONE = ZoneInfo("Europe/Oslo")
SECURITY_LEVEL = {"id": "10010", "name": "Security team only"}
CATEGORY = {"To Do": "new", "In Progress": "indeterminate", "Done": "done"}
JQL = re.compile(
    r"project in \((?P<projects>[A-Z, ]+)\)(?: AND updated >= \"(?P<since>[\d/: ]+)\")? ORDER BY updated ASC, key ASC"
)


def shown(moment: datetime) -> str:
    return moment.astimezone(ZONE).strftime("%Y-%m-%dT%H:%M:%S.000%z")


def document(text: str) -> Row:
    """Text in the Atlassian Document Format."""
    return {
        "type": "doc",
        "version": 1,
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}],
    }


def version_id(release: Release) -> str:
    return str(10_000 + list(names.PRODUCTS).index(release.product) * 100 + int(release.name.replace(".", "")) % 1000)


def version_row(release: Release, now: datetime) -> Row:
    return {
        "id": version_id(release),
        "name": release.name,
        "released": bool(release.released_on and release.released_on <= now.date()),
        "releaseDate": release.planned_on.isoformat(),
        "archived": False,
    }


def issue_row(office: Office, version: Version[Issue], created: datetime, fields: list[str] | None) -> Row:
    issue = version.value
    assert issue is not None
    releases = [r for r in office.world.releases if r.product == issue.product and r.name == issue.fix_version]
    values: Row = {
        "summary": issue.summary,
        "description": document(issue.description),
        "issuetype": {"name": issue.kind},
        "project": {"key": issue.product, "name": names.PRODUCTS[issue.product]},
        "priority": {"name": issue.priority},
        "status": {"name": issue.status, "statusCategory": {"key": CATEGORY[issue.status]}},
        "resolution": {"name": issue.resolution} if issue.resolution else None,
        "fixVersions": [version_row(release, office.now) for release in releases],
        "labels": list(issue.customer_labels),
        "created": shown(created),
        "updated": shown(version.at),
    }
    if issue.restricted:
        values["security"] = SECURITY_LEVEL
    if fields is not None:
        values = {name: value for name, value in values.items() if name in fields}
    return {
        "id": str(100_000 + sum(issue.key.encode()) * 1000 + issue.number),
        "key": issue.key,
        "fields": values,
    }


def search(office: Office, jql: str) -> list[tuple[Version[Issue], datetime]]:
    query = JQL.fullmatch(jql.strip())
    if not query:
        raise Refused(400, {"errorMessages": [f"Error in the JQL Query: {jql[:120]}"], "errors": {}})
    projects = {key.strip() for key in query["projects"].split(",")}
    unknown = projects - set(names.PRODUCTS)
    if unknown:
        message = f"The value '{min(unknown)}' does not exist for the field 'project'."
        raise Refused(400, {"errorMessages": [message], "errors": {}})
    since = None
    if query["since"]:
        since = datetime.strptime(query["since"], "%Y/%m/%d %H:%M").replace(tzinfo=ZONE)
    rows = [
        (version, created)
        for _, created, version in office.visible(office.world.issues)
        if version.value and version.value.product in projects and (since is None or version.at >= since)
    ]
    return sorted(rows, key=lambda row: (row[0].at, row[0].value.key if row[0].value else ""))


def router(office: Office) -> APIRouter:
    expected = "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()

    def signed_in(authorization: Annotated[str | None, Header()] = None) -> None:
        if authorization != expected:
            raise Refused(401, {"message": "Client must be authenticated to access this resource."})

    api = APIRouter(prefix="/jira/rest/api/3", dependencies=[Depends(office.disturb), Depends(signed_in)])

    @api.get("/myself")
    def myself() -> Row:
        return {"accountId": guid("jira", CLIENT_ID), "displayName": "Customer graph", "timeZone": ZONE.key}

    @api.get("/search/jql")
    def search_jql(
        jql: str,
        nextPageToken: str | None = None,
        maxResults: Annotated[int, Query(ge=1, le=100)] = 50,
        fields: str = "id",
    ) -> Row:
        rows = search(office, jql)
        start = int(base64.urlsafe_b64decode(nextPageToken).decode()) if nextPageToken else 0
        page, following = page_of(rows, start, maxResults)
        wanted = None if fields in ("*all", "*navigable") else fields.split(",")
        answer: Row = {"issues": [issue_row(office, version, created, wanted) for version, created in page]}
        answer["isLast"] = following is None
        if following is not None:
            answer["nextPageToken"] = base64.urlsafe_b64encode(str(following).encode()).decode()
        return answer

    api.include_router(_projects(office))
    return api


def _projects(office: Office) -> APIRouter:
    """Versions, and the three places where Jira keeps who may see what."""
    api = APIRouter()

    @api.get("/project/{key}/versions")
    def versions(key: str) -> list[Row]:
        found = [version_row(r, office.now) for r in office.world.releases if r.product == key]
        if not found:
            raise Refused(404, {"errorMessages": [f"No project could be found with key '{key}'."], "errors": {}})
        return found

    @api.get("/project/{key}/permissionscheme")
    def permission_scheme(key: str, expand: str = "") -> Row:
        browse = {"holder": _group_holder(Group.ALL_STAFF), "permission": "BROWSE_PROJECTS"}
        return {
            "id": 10_000,
            "name": f"{key} scheme",
            "permissions": [browse] if "permissions" in expand else [],
        }

    @api.get("/issuesecurityschemes/level")
    def levels() -> Row:
        level = {**SECURITY_LEVEL, "isDefault": False, "issueSecuritySchemeId": "10001"}
        return {"startAt": 0, "maxResults": 50, "total": 1, "isLast": True, "values": [level]}

    @api.get("/issuesecurityschemes/level/member")
    def level_members() -> Row:
        member = {
            "id": "10100",
            "issueSecurityLevelId": SECURITY_LEVEL["id"],
            "holder": _group_holder(Group.SECURITY),
        }
        return {"startAt": 0, "maxResults": 50, "total": 1, "isLast": True, "values": [member]}

    return api


def _group_holder(group: Group) -> Row:
    return {"type": "group", "parameter": group.value, "value": guid("jira group", group)}
