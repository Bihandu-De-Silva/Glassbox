"""Tell whoever runs the service whether it is alive and whether it can work."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from glassbox.api.problems import Problem
from glassbox.api.service import CurrentService
from glassbox.store import check_tables

router = APIRouter()


class Alive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["alive"] = "alive"


class Ready(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ready"] = "ready"


@router.get("/healthz", summary="Is the service running?")
async def alive() -> Alive:  # Without a thread, so that it also answers when all are busy
    return Alive()


@router.get(
    "/readyz",
    summary="Can the service take applications?",
    responses={503: {"model": Problem, "description": "The database is unavailable"}},
)
def ready(service: CurrentService) -> Ready:
    """Check the database. The bundle was checked at the start, which fails without one."""
    check_tables(service.engine)
    return Ready()
