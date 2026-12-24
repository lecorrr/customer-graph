"""Microsoft Graph: people and groups, mailboxes, and the SharePoint libraries with their permissions."""

import base64
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Header, Request, Response

from larkmoor.apis import tokens
from larkmoor.apis.office import (
    CLIENT_ID,
    CLIENT_SECRET,
    TENANT,
    TOKEN_SECONDS,
    Office,
    Refused,
    page_of,
)
from larkmoor.world.model import File, Group, Mail, Staff, Timeline, Version
from larkmoor.world.people import group_oid, in_group
from larkmoor.world.seeded import graph_id, guid

AUDIENCE = "graph"
Row = dict[str, Any]
SITES = ("Contracts", "Customer Success", "Releases", "Legal", "Revenue")
SHARING_CHANGES = "deltashowsharingchanges"


def moment_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def drive_id(site: str) -> str:
    return graph_id("b!", "drive", site)


def refused(status: int, code: str, message: str) -> Refused:
    return Refused(status, {"error": {"code": code, "message": message}})


@dataclass(frozen=True, slots=True)
class DeltaState:
    """What a delta or next link remembers. ``until`` keeps the pages of one round consistent."""

    since: str | None
    until: str
    start: int = 0

    def encode(self) -> str:
        return base64.urlsafe_b64encode(json.dumps([self.since, self.until, self.start]).encode()).decode()

    @classmethod
    def decode(cls, token: str) -> "DeltaState":
        try:
            since, until, start = json.loads(base64.urlsafe_b64decode(token))
        except ValueError as e:
            raise refused(410, "syncStateNotFound", "The sync state is not valid. Start again.") from e
        return cls(since, until, start)


@dataclass(frozen=True, slots=True)
class Change[T]:
    created: bool
    version: Version[T]


class Deltas:
    """Pages through what changed since the last delta link."""

    def __init__(self, office: Office) -> None:
        self.office = office

    def answer(
        self, request: Request, default_size: int, rows: Callable[[datetime | None, datetime], list[Row]]
    ) -> Row:
        state = self._state(request)
        since = datetime.fromisoformat(state.since) if state.since else None
        found = rows(since, datetime.fromisoformat(state.until))
        page, following = page_of(found, state.start, _page_size(request, default_size))
        link = str(request.url.replace(query=""))
        if following is not None:
            token = DeltaState(state.since, state.until, following).encode()
            return {"value": page, "@odata.nextLink": f"{link}?$skiptoken={quote(token)}"}
        # The next round starts where this one ended and looks at the time of its own first call.
        return {"value": page, "@odata.deltaLink": f"{link}?$deltatoken={quote(state.until)}"}

    def _state(self, request: Request) -> DeltaState:
        if "$skiptoken" in request.query_params:
            return DeltaState.decode(request.query_params["$skiptoken"])
        return DeltaState(request.query_params.get("$deltatoken"), self.office.now.isoformat())


def _page_size(request: Request, default: int) -> int:
    wanted = re.search(r"odata\.maxpagesize=(\d+)", request.headers.get("prefer", ""))
    return min(int(wanted[1]), 200) if wanted else default


def changes[T](timelines: tuple[Timeline[T], ...], since: datetime | None, until: datetime) -> Iterator[Change[T]]:
    for timeline in timelines:
        version = timeline.at(until)
        if version and (since is None or version.at > since):
            yield Change(since is None or timeline.created_at > since, version)


def message_row(mail: Mail, holder: Staff) -> Row:
    def address(name: str, email: str) -> Row:
        return {"emailAddress": {"name": name, "address": email}}

    return {
        "id": graph_id("AAMk", mail.message_id, holder.oid),
        "internetMessageId": mail.message_id,
        "conversationId": mail.conversation,
        "subject": mail.subject,
        "from": address(*mail.sender),
        "toRecipients": [address(*person) for person in mail.to],
        "ccRecipients": [address(*person) for person in mail.cc],
        "sentDateTime": moment_text(mail.sent_at),
        "body": {"contentType": "html", "content": mail.html},
    }


def file_row(change: Change[File], address: str) -> Row:
    file, at = change.version.value, change.version.at
    assert file is not None
    drive = drive_id(file.site)
    row: Row = {
        "id": file.item_id,
        "name": file.name,
        "eTag": f'"{guid(file.item_id, at)}"',
        # Changes only when the content does, so a new permission does not cause a download.
        "cTag": f'"{guid(file.item_id, file.name)}"',
        "webUrl": f"{address}/sites/{quote(file.site)}/{quote(file.folder)}/{quote(file.name)}",
        "lastModifiedDateTime": moment_text(at),
        "lastModifiedBy": {"user": {"id": file.author.oid, "displayName": file.author.name}},
        "parentReference": {"driveId": drive, "path": f"/drives/{drive}/root:/{file.folder}"},
        "file": {"mimeType": file.mime},
    }
    if not change.created:
        row["@microsoft.graph.sharedChanged"] = "True"
    return row


def permission_rows(file: File) -> list[Row]:
    rows: list[Row] = []
    for holder in file.shared_with:
        if isinstance(holder, Group):
            granted = {"group": {"id": group_oid(holder), "displayName": holder.value}}
        else:
            granted = {"user": {"id": holder.oid, "displayName": holder.name, "email": holder.email}}
        rows.append({"id": guid(file.item_id, str(granted)), "roles": ["read"], "grantedToV2": granted})
    return rows


class Library:
    """Files by id. Rendering a scan takes a moment, so content is kept."""

    def __init__(self, office: Office) -> None:
        self.office = office
        self._files = {timeline.key: timeline for timeline in office.world.files}
        self.content = lru_cache(maxsize=512)(self._render)

    def current(self, item_id: str) -> File:
        timeline = self._files.get(item_id)
        version = timeline.at(self.office.now) if timeline else None
        if version is None or version.value is None:
            raise refused(404, "itemNotFound", "The resource could not be found.")
        return version.value

    def _render(self, item_id: str) -> bytes:
        return self.current(item_id).content()


def router(office: Office) -> APIRouter:
    def signed_in(authorization: Annotated[str | None, Header()] = None) -> None:
        body = {"error": {"code": "InvalidAuthenticationToken", "message": "Access token is empty or expired."}}
        tokens.require(authorization, AUDIENCE, office.now, body)

    api = APIRouter(prefix="/graph", dependencies=[Depends(office.disturb)])
    protected = [Depends(signed_in)]
    deltas = Deltas(office)
    api.include_router(_sign_in(office))
    api.include_router(_people(office, deltas), prefix="/v1.0", dependencies=protected)
    api.include_router(_mail(office, deltas), prefix="/v1.0", dependencies=protected)
    api.include_router(_sites(), prefix="/v1.0", dependencies=protected)
    api.include_router(_files(office, deltas), prefix="/v1.0", dependencies=protected)
    return api


def _sign_in(office: Office) -> APIRouter:
    api = APIRouter()

    @api.post(f"/{TENANT}/oauth2/v2.0/token")
    def sign_in(
        grant_type: Annotated[str, Form()],
        client_id: Annotated[str, Form()],
        client_secret: Annotated[str, Form()],
        scope: Annotated[str, Form()],
    ) -> Row:
        known = (client_id, client_secret) == (CLIENT_ID, CLIENT_SECRET) and scope.endswith("/.default")
        if grant_type != "client_credentials" or not known:
            raise Refused(
                401, {"error": "invalid_client", "error_description": "AADSTS7000215: Invalid client secret."}
            )
        return {
            "token_type": "Bearer",
            "expires_in": TOKEN_SECONDS,
            "access_token": tokens.issue(AUDIENCE, office.now),
        }

    return api


def _people(office: Office, deltas: Deltas) -> APIRouter:
    """Nobody joins or leaves Larkmoor, so a second round has no news."""
    api = APIRouter()
    staff = office.world.staff

    @api.get("/users/delta")
    def users(request: Request) -> Row:
        rows = [
            {
                "id": p.oid,
                "displayName": p.name,
                "mail": p.email,
                "userPrincipalName": p.sign_in_name,
                "jobTitle": p.title,
                "accountEnabled": True,
            }
            for p in staff
        ]
        return deltas.answer(request, 100, lambda since, _: [] if since else rows)

    @api.get("/groups/delta")
    def groups(request: Request) -> Row:
        rows = [
            {
                "id": group_oid(group),
                "displayName": group.value,
                "members@delta": [
                    {"@odata.type": "#microsoft.graph.user", "id": person.oid} for person in in_group(staff, group)
                ],
            }
            for group in Group
        ]
        return deltas.answer(request, 100, lambda since, _: [] if since else rows)

    return api


def _mail(office: Office, deltas: Deltas) -> APIRouter:
    api = APIRouter()
    staff = {person.oid: person for person in office.world.staff}

    @api.get("/users/{user_id}/mailFolders/{folder}/messages/delta")
    def messages(request: Request, user_id: str, folder: str) -> Row:
        holder = staff.get(user_id)
        if holder is None or folder not in ("inbox", "sentitems"):
            raise refused(404, "ErrorInvalidUser", f"The mailbox {user_id}/{folder} does not exist.")

        def rows(since: datetime | None, until: datetime) -> list[Row]:
            mails = [change.version.value for change in changes(office.world.mails, since, until)]
            held = [mail for mail in mails if mail and holder in mail.holders]
            own = folder == "sentitems"
            return [message_row(mail, holder) for mail in held if (mail.sender[1] == holder.email) == own]

        return deltas.answer(request, 10, rows)

    return api


def _sites() -> APIRouter:
    api = APIRouter()
    ids = {graph_id("larkmoor.example,", site): site for site in SITES}

    @api.get("/sites")
    def sites(search: str = "*") -> Row:
        return {"value": [{"id": key, "displayName": site} for key, site in ids.items() if search in ("*", site)]}

    @api.get("/sites/{site_id}/drives")
    def drives(site_id: str) -> Row:
        if site_id not in ids:
            raise refused(404, "itemNotFound", "The site does not exist.")
        return {"value": [{"id": drive_id(ids[site_id]), "name": "Documents", "driveType": "documentLibrary"}]}

    return api


def _files(office: Office, deltas: Deltas) -> APIRouter:
    api = APIRouter()
    library = Library(office)

    @api.get("/drives/{drive}/root/delta")
    def files(request: Request, drive: str) -> Row:
        # Without this preference Graph stays silent about files whose permissions alone changed.
        with_sharing = SHARING_CHANGES in request.headers.get("prefer", "").lower()

        def rows(since: datetime | None, until: datetime) -> list[Row]:
            found = [change for change in changes(office.world.files, since, until) if change.created or with_sharing]
            return [
                file_row(c, office.address)
                for c in found
                if c.version.value and drive_id(c.version.value.site) == drive
            ]

        return deltas.answer(request, 200, rows)

    @api.get("/drives/{drive}/items/{item_id}/permissions")
    def permissions(drive: str, item_id: str) -> Row:
        return {"value": permission_rows(library.current(item_id))}

    @api.get("/drives/{drive}/items/{item_id}/content")
    def content(drive: str, item_id: str) -> Response:
        return Response(library.content(item_id), media_type=library.current(item_id).mime)

    return api
