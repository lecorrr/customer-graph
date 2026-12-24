"""Clari: the forecasts sales submitted for the last, the current and the next quarter."""

from collections.abc import Iterator, Mapping
from datetime import date, datetime

from pydantic import BaseModel, ValidationError

from customer_graph.core.directory import AccessRules, Directory
from customer_graph.core.records import Record, System, access_entry
from customer_graph.core.validation import what_is_wrong
from customer_graph.sources.http import Api, SourceError
from customer_graph.sources.source import Cursor

POLL_SECONDS = 5.0
MAX_POLLS = 120
WAITING = {"SCHEDULED", "STARTED"}


class Entry(BaseModel):
    """The names inside a result are our reading of public examples; Clari does not publish them."""

    fieldId: str
    timePeriodId: str
    userId: str
    forecastValue: float
    currency: str
    updatedOn: datetime


class ClariUser(BaseModel):
    userId: str
    name: str
    email: str


class Export(BaseModel):
    users: list[ClariUser]
    entries: list[Entry]


def quarters_around(day: date) -> tuple[str, str, str]:
    number = day.year * 4 + (day.month - 1) // 3
    before, now, after = (f"{(number + step) // 4}_Q{(number + step) % 4 + 1}" for step in (-1, 0, 1))
    return before, now, after


class Clari:
    system = System.CLARI

    def __init__(self, api: Api, directory: Directory, rules: AccessRules, forecast_id: str, today: date) -> None:
        self._api = api
        self._directory = directory
        self._rules = rules
        self._forecast_id = forecast_id
        self._today = today

    def next_cursor(self) -> Cursor:
        """None is needed: Clari has no changes feed, and three quarters are small."""
        return {}

    def fetch(self, cursor: Mapping[str, str], now: datetime) -> Iterator[Record]:
        readers = self._directory.group_ids(self._rules.forecast_groups)
        seen: set[str] = set()
        # All are asked for at once, because Clari takes its time for each.
        jobs = {quarter: self._start(quarter) for quarter in quarters_around(self._today)}
        for quarter, job in jobs.items():
            export = self._result(quarter, job)
            people = {user.userId: user for user in export.users}
            for entry in export.entries:
                person = people.get(entry.userId)
                if person is None:
                    raise SourceError(f"Clari sent a forecast of the unknown user {entry.userId}")
                if person.email not in seen:
                    seen.add(person.email)
                    own = self._directory.user(person.email)
                    entries = readers | ({own} if own else set())
                    yield access_entry(self.system, f"forecast/{person.email}", entries, now)
                yield Record(
                    system=self.system,
                    entity="forecast",
                    key=f"{person.email}/{quarter}/{entry.fieldId}/{entry.updatedOn.isoformat()}",
                    changed_at=entry.updatedOn,
                    access=f"forecast/{person.email}",
                    body={**entry.model_dump(mode="json"), "email": person.email, "name": person.name},
                )

    def _start(self, quarter: str) -> str:
        body = {
            "timePeriod": quarter,
            "typesToExport": ["forecast"],
            "exportFormat": "JSON",
            "currency": "USD",
            "includeHistorical": True,
        }
        return str(self._api.post_json(f"/export/forecast/{self._forecast_id}", body)["jobId"])

    def _result(self, quarter: str, job: str) -> Export:
        for _ in range(MAX_POLLS):
            status = self._api.get_json(f"/export/jobs/{job}")["job"]["status"]
            if status == "DONE":
                break
            if status not in WAITING:
                raise SourceError(f"Clari's export of {quarter} ended as {status}")
            self._api.sleep(POLL_SECONDS)
        else:
            raise SourceError(f"Clari's export of {quarter} was not done after {MAX_POLLS} checks")
        try:
            return Export.model_validate(self._api.get_json(f"/export/jobs/{job}/results"))
        except ValidationError as e:
            raise SourceError(f"Clari's export of {quarter} has an unexpected shape: {what_is_wrong(e)}") from None
