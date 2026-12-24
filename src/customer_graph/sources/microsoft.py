"""Microsoft 365: people and groups, mail exchanged with customers, and SharePoint files."""

from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any

from customer_graph.core.directory import AccessRules, Directory, Person
from customer_graph.core.records import Record, System, access_entry, present_keys
from customer_graph.landing import Landing
from customer_graph.sources.http import Api, SourceError
from customer_graph.sources.source import Cursor

FOLDERS = ("inbox", "sentitems")
MESSAGE_FIELDS = "internetMessageId,conversationId,subject,from,toRecipients,ccRecipients,sentDateTime,body"
MAIL_PAGE = {"Prefer": "odata.maxpagesize=100"}
# Without these, Graph says nothing about a file whose permissions alone changed.
FILE_CHANGES = {
    "Prefer": "deltashowremovedasdeleted, deltatraversepermissiongaps, deltashowsharingchanges, hierarchicalsharing"
}
EVERYBODY = "all-staff"
READABLE = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def read_directory(api: Api) -> Directory:
    """Everybody and every group. Asked for in full on each run, before any other system."""
    users = _all_pages(api, "/v1.0/users/delta?$select=id,displayName,mail,userPrincipalName,jobTitle,accountEnabled")
    groups = _all_pages(api, "/v1.0/groups/delta?$select=id,displayName,members")
    directory = Directory()
    for user in users:
        if user.get("mail") and user.get("accountEnabled", True):
            email = user["mail"].lower()
            directory.people[email] = Person(
                user["id"], user["displayName"], email, user["userPrincipalName"].lower(), user.get("jobTitle")
            )
    for group in groups:
        name = group["displayName"]
        if name in directory.groups:
            raise SourceError(f"two groups are called '{name}', so access rules cannot name it")
        directory.groups[name] = group["id"]
        directory.members[group["id"]] = frozenset(member["id"] for member in group.get("members@delta", []))
    return directory


def _all_pages(api: Api, url: str) -> Iterator[dict[str, Any]]:
    while True:
        answer = api.get_json(url)
        yield from answer["value"]
        if "@odata.nextLink" not in answer:
            return
        url = answer["@odata.nextLink"]


class MicrosoftGraph:
    system = System.MICROSOFT

    def __init__(
        self,
        api: Api,
        landing: Landing,
        directory: Directory,
        rules: AccessRules,
        sites: Sequence[str],
        domain: str,
    ) -> None:
        self._api = api
        self._landing = landing
        self._directory = directory
        self._rules = rules
        self._sites = tuple(sites)
        self._own_domain = domain.lower()
        self._cursor: Cursor = {}

    def next_cursor(self) -> Cursor:
        return dict(self._cursor)

    def fetch(self, cursor: Mapping[str, str], now: datetime) -> Iterator[Record]:
        self._cursor = dict(cursor)
        yield from self._people(now)
        for person in sorted(self._directory.people_in(self._rules.mailbox_groups)):
            yield access_entry(self.system, f"mailbox/{person}", {person}, now)
            for folder in FOLDERS:
                yield from self._mail(person, folder, now)
        for site in self._sites:
            yield from self._files(site, now)

    def _people(self, now: datetime) -> Iterator[Record]:
        yield access_entry(self.system, EVERYBODY, self._directory.group_ids([self._rules.all_staff]), now)
        people = self._directory.people.values()
        for person in people:
            groups = sorted(self._directory.groups_of(person.oid))
            body = {
                "name": person.name, "email": person.email, "sign_in_name": person.sign_in_name,
                "title": person.title, "groups": groups,
            }  # fmt: skip
            yield Record(self.system, "person", person.oid, now, EVERYBODY, body)
        yield present_keys(self.system, "person", {person.oid for person in people}, now)

    def _delta(self, name: str, start: str, headers: Mapping[str, str]) -> Iterator[dict[str, Any]]:
        """Changes since the link kept under ``name``. Graph forgets old links; then all is read again."""
        url = self._cursor.get(name, start)
        while True:
            try:
                answer = self._api.get_json(url, headers=headers)
            except SourceError as e:
                if e.status != 410 or url == start:
                    raise
                url = start
                continue
            yield from answer["value"]
            if "@odata.deltaLink" in answer:
                self._cursor[name] = answer["@odata.deltaLink"]
                return
            url = answer["@odata.nextLink"]

    def _mail(self, person: str, folder: str, now: datetime) -> Iterator[Record]:
        start = f"/v1.0/users/{person}/mailFolders/{folder}/messages/delta?$select={MESSAGE_FIELDS}"
        for row in self._delta(f"mail/{person}/{folder}", start, MAIL_PAGE):
            key = f"{person}/{row['id']}"
            access = f"mailbox/{person}"
            if "@removed" in row:
                yield Record(self.system, "mail", key, now, access, {"id": row["id"]}, deleted=True)
            elif self._is_with_outsiders(row):
                sent = datetime.fromisoformat(row["sentDateTime"])
                yield Record(self.system, "mail", key, sent, access, {**row, "mailbox": person})

    def _is_with_outsiders(self, row: dict[str, Any]) -> bool:
        people = [row["from"], *row["toRecipients"], *row["ccRecipients"]]
        domains = {person["emailAddress"]["address"].rpartition("@")[2].lower() for person in people}
        return bool(domains - {self._own_domain})

    def _files(self, site: str, now: datetime) -> Iterator[Record]:
        for drive in self._drives(site):
            start = f"/v1.0/drives/{drive}/root/delta"
            for row in self._delta(f"drive/{drive}", start, FILE_CHANGES):
                access = f"file/{row['id']}"
                if "deleted" in row:
                    yield Record(self.system, "file", row["id"], now, access, {"id": row["id"]}, deleted=True)
                elif "file" in row:
                    yield access_entry(self.system, access, self._readers(drive, row["id"]), now)
                    changed = datetime.fromisoformat(row["lastModifiedDateTime"])
                    body = {**row, "site": site, "content": self._content(drive, row)}
                    yield Record(self.system, "file", row["id"], changed, access, body)

    def _drives(self, site: str) -> list[str]:
        found = [row["id"] for row in _all_pages(self._api, f"/v1.0/sites?search={site}") if row["displayName"] == site]
        if len(found) != 1:
            raise SourceError(f"expected one SharePoint site called '{site}', found {len(found)}")
        return [row["id"] for row in _all_pages(self._api, f"/v1.0/sites/{found[0]}/drives")]

    def _content(self, drive: str, row: dict[str, Any]) -> str | None:
        """Downloads a version once. ``cTag`` changes with the content, not with the permissions."""
        if row["file"]["mimeType"] not in READABLE:
            return None
        path = self._landing.content_path(row["id"], row["cTag"])
        if not self._landing.store.exists(path):
            answer = self._api.get(f"/v1.0/drives/{drive}/items/{row['id']}/content")
            self._landing.store.write(path, answer.content)
        return path

    def _readers(self, drive: str, item: str) -> set[str]:
        """Groups and people a file is shared with. A link or a SharePoint group names no Entra id,
        so it gives nobody access."""
        readers = set()
        for permission in _all_pages(self._api, f"/v1.0/drives/{drive}/items/{item}/permissions"):
            holders = [permission.get("grantedToV2"), *permission.get("grantedToIdentitiesV2", [])]
            for holder in filter(None, holders):
                identity = holder.get("group") or holder.get("user") or {}
                if "id" in identity:
                    readers.add(identity["id"])
        return readers
