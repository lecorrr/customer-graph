"""Clari's export API: ask for an export, wait for the job, fetch its result.

The paths, the job states and the request body follow Clari's public examples. The field names
inside a result are not published in full, so they are our reading and need one check against a
real export."""

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from larkmoor.apis.office import CLIENT_SECRET, Office, Refused
from larkmoor.world.seeded import guid

Row = dict[str, Any]
FIELDS = {"commit": "Commit", "best_case": "Best Case"}


class ExportRequest(BaseModel):
    timePeriod: str = Field(pattern=r"^\d{4}_Q[1-4]$")
    typesToExport: list[str]
    exportFormat: str = "JSON"
    currency: str = "USD"
    includeHistorical: bool = False


def result_of(office: Office, period: str, *, historical: bool) -> Row:
    known = [f for f in office.world.forecasts if f.quarter == period and f.submitted_at <= office.now]
    if not historical:
        known = list({(f.staff.oid, f.kind): f for f in known}.values())
    users = {f.staff.oid: f.staff for f in known}
    return {
        "users": [{"userId": oid, "name": p.name, "email": p.email} for oid, p in users.items()],
        "fields": [{"fieldId": key, "fieldName": name, "fieldType": "FORECAST"} for key, name in FIELDS.items()],
        "timePeriods": [{"timePeriodId": period, "type": "QUARTER"}],
        "entries": [
            {
                "fieldId": f.kind,
                "timePeriodId": period,
                "userId": f.staff.oid,
                "forecastValue": float(f.amount),
                "currency": "USD",
                "updatedOn": f.submitted_at.isoformat(),
            }
            for f in known
        ],
    }


def router(office: Office) -> APIRouter:
    def signed_in(apikey: Annotated[str | None, Header()] = None) -> None:
        if apikey != CLIENT_SECRET:
            raise Refused(401, {"message": "Unauthorized"})

    api = APIRouter(prefix="/clari/v4", dependencies=[Depends(office.disturb), Depends(signed_in)])
    jobs: dict[str, tuple[Row, int]] = {}

    @api.post("/export/forecast/{forecast_id}")
    def export(forecast_id: str, request: ExportRequest) -> Row:
        if request.exportFormat != "JSON" or "forecast" not in request.typesToExport:
            raise Refused(400, {"message": "only forecasts as JSON are simulated"})
        job_id = guid("clari", forecast_id, request.timePeriod, office.now, len(jobs))
        jobs[job_id] = (result_of(office, request.timePeriod, historical=request.includeHistorical), 0)
        return {"jobId": job_id}

    @api.get("/export/jobs/{job_id}")
    def status(job_id: str) -> Row:
        """A job is scheduled, then started, then done: one step each time somebody asks."""
        if job_id not in jobs:
            raise Refused(404, {"message": "job not found"})
        result, asked = jobs[job_id]
        jobs[job_id] = (result, asked + 1)
        states = ("SCHEDULED", "STARTED", "DONE")
        created = office.now - timedelta(seconds=asked)
        return {"job": {"jobId": job_id, "status": states[min(asked, 2)], "createdAt": created.isoformat()}}

    @api.get("/export/jobs/{job_id}/results")
    def results(job_id: str) -> Row:
        if job_id not in jobs or jobs[job_id][1] < 3:
            raise Refused(404, {"message": "the job has no result yet"})
        return jobs[job_id][0]

    return api
