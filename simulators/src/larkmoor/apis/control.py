"""What only a simulator has: moving the clock on, causing faults, and naming the staff."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from larkmoor.apis.office import Office, Refused


class Clock(BaseModel):
    now: datetime


class Faults(BaseModel):
    throttle_every: int = Field(0, ge=0)
    fail_every: int = Field(0, ge=0)


def router(office: Office) -> APIRouter:
    api = APIRouter(prefix="/control")

    @api.get("/clock")
    def clock() -> Clock:
        return Clock(now=office.now)

    @api.post("/clock")
    def move(clock: Clock) -> Clock:
        try:
            office.move_to(clock.now)
        except ValueError as e:
            raise Refused(400, {"error": str(e)}) from e
        return Clock(now=office.now)

    @api.post("/faults")
    def faults(wanted: Faults) -> Faults:
        office.throttle_every = wanted.throttle_every
        office.fail_every = wanted.fail_every
        return wanted

    @api.get("/people")
    def people() -> list[dict[str, Any]]:
        return [
            {
                "name": p.name,
                "email": p.email,
                "title": p.title,
                "territory": p.territory,
                "groups": list(p.groups),
            }
            for p in office.world.staff
        ]

    return api
