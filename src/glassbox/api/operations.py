"""The emergency stop. While it is on, no application is approved without a person."""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from glassbox.api.problems import Problem
from glassbox.api.service import CurrentService
from glassbox.audit import append
from glassbox.domain import Switch
from glassbox.store import SqlAuditLog, add_switch, get_switch

router = APIRouter(prefix="/v1/operations")
log = logging.getLogger(__name__)


def set_auto_approval(
    engine: Engine, key: SecretStr, *, paused: bool, reason: str, by: str
) -> None:
    """Stop or allow automatic approval, and record who did it and why in the audit log.

    It applies to the next application. Decisions made earlier stay as they are.
    """
    switch = Switch(paused=paused, reason=reason, changed_by=by, changed_at=datetime.now(UTC))
    with Session(engine) as session, session.begin():
        add_switch(session, switch)
        append(
            SqlAuditLog(session),
            key,
            event_type="auto_approval_paused" if paused else "auto_approval_resumed",
            payload=switch.model_dump(mode="json"),
            occurred_at=switch.changed_at,
        )


def is_paused(session: Session) -> bool:
    """Say whether a person has to look at every application. In doubt, one has to."""
    switch = _read(session)
    return switch is None or switch.paused


def _read(session: Session) -> Switch | None:
    try:
        switch = get_switch(session)
    except (SQLAlchemyError, ValidationError):
        switch = None
    if switch is None:
        log.error("The emergency stop cannot be read. Every application goes to a person.")
    return switch


class AutoApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paused: bool
    reason: str | None = Field(description="Empty when the switch cannot be read")
    since: datetime | None


@router.get(
    "/auto-approval",
    summary="See whether automatic approval is stopped",
    responses={
        401: {"model": Problem, "description": "The token is missing, wrong or expired"},
        403: {"model": Problem, "description": "The account may not do this"},
        503: {"model": Problem, "description": "The database is unavailable"},
    },
)
def show_auto_approval(service: CurrentService, response: Response) -> AutoApproval:
    """Return the position of the emergency stop. Only the command line can change it."""
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        switch = _read(session)
    if switch is None:
        return AutoApproval(paused=True, reason=None, since=None)
    return AutoApproval(paused=switch.paused, reason=switch.reason, since=switch.changed_at)
