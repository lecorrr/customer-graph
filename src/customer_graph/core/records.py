"""What a connector hands over: records as their system sent them, and who may read them."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class System(StrEnum):
    SALESFORCE = "salesforce"
    CLARI = "clari"
    JIRA = "jira"
    SERVICENOW = "servicenow"
    MICROSOFT = "microsoft"
    # What was read out of documents: passages, contract terms, promises.
    READING = "reading"


ACCESS = "access"
PRESENT = "present"


@dataclass(frozen=True, slots=True)
class Record:
    """``access`` names the entry that lists the readers. Entries are sent again on every run,
    because most systems change a permission without touching the records under it."""

    system: System
    entity: str
    key: str
    changed_at: datetime
    access: str
    body: Mapping[str, Any]
    deleted: bool = False

    def to_line(self) -> str:
        """One line of JSON. The body stays text, so the lakehouse keeps it as it was received."""
        row = {
            "system": self.system,
            "entity": self.entity,
            "key": self.key,
            "changed_at": self.changed_at.astimezone(UTC).isoformat(),
            "access": self.access,
            "deleted": self.deleted,
            "body": json.dumps(self.body, ensure_ascii=False, sort_keys=True),
        }
        return json.dumps(row, ensure_ascii=False)


def access_entry(system: System, key: str, readers: set[str], at: datetime) -> Record:
    return Record(system, ACCESS, key, at, access="", body={"readers": sorted(readers)})


def present_keys(system: System, entity: str, keys: set[str], at: datetime) -> Record:
    """Everything that still exists, for systems that do not report what was deleted."""
    return Record(system, PRESENT, entity, at, access="", body={"keys": sorted(keys)})
