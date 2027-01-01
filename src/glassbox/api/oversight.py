"""Show whether human review is real. For auditors in total, and for officers about themselves."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.orm import Session

from glassbox.api.permissions import CurrentStaff
from glassbox.api.problems import Problem
from glassbox.api.service import CurrentService
from glassbox.audit import append
from glassbox.domain import Lane, ReviewFigures
from glassbox.policy import WARN_AFTER, confirmed_in_a_row, measure, measure_by
from glassbox.store import SqlAuditLog, list_reviewed

router = APIRouter(prefix="/v1/oversight")
INVENTED_GROUPS = ("men", "women")


class LaneFigures(BaseModel):
    lane: Lane
    figures: ReviewFigures


class MonthFigures(BaseModel):
    month: str = Field(description="In UTC", examples=["2027-01"])
    figures: ReviewFigures


class GroupFigures(BaseModel):
    group: str
    figures: ReviewFigures


class Row(BaseModel):
    """An officer who has confirmed many proposals in a row. That can have good reasons."""

    officer: str
    confirmed: int


class Oversight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: ReviewFigures
    by_lane: list[LaneFigures]
    by_month: list[MonthFigures]
    by_group: list[GroupFigures] | None = Field(
        description="In the demo only, with invented labels. The service knows no real ones"
    )
    long_rows: list[Row]
    warn_after: int


class OwnOversight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    figures: ReviewFigures
    confirmed_in_a_row: int
    warn_after: int


_ANSWERS: dict[int | str, dict[str, object]] = {
    401: {"model": Problem, "description": "The token is missing, wrong or expired"},
    403: {"model": Problem, "description": "The account may not do this"},
    503: {"model": Problem, "description": "The database is unavailable"},
}


@router.get("", summary="See how people decide", responses=_ANSWERS)
def show_oversight(service: CurrentService, response: Response) -> Oversight:
    """Return override rate, time and agreement, without a ranking of officers."""
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        cases = list_reviewed(session)
    officers = sorted({case.officer for case in cases})
    rows = [
        Row(
            officer=officer,
            confirmed=confirmed_in_a_row(
                (case.lane, case.verdict) for case in reversed(cases) if case.officer == officer
            ),
        )
        for officer in officers
    ]
    groups = measure_by(cases, lambda case: invented_group(case.decision_id))
    return Oversight(
        total=measure(cases),
        by_lane=[
            LaneFigures(lane=lane, figures=figures)
            for lane, figures in sorted(measure_by(cases, lambda case: case.lane).items())
        ],
        by_month=[
            MonthFigures(month=month, figures=figures)
            for month, figures in sorted(
                measure_by(cases, lambda case: f"{case.decided_at:%Y-%m}").items()
            )
        ],
        by_group=[GroupFigures(group=name, figures=groups[name]) for name in sorted(groups)]
        if service.demo
        else None,
        long_rows=[row for row in rows if row.confirmed >= WARN_AFTER],
        warn_after=WARN_AFTER,
    )


@router.get("/mine", summary="See how you decide", responses=_ANSWERS)
def show_own_oversight(
    officer: CurrentStaff, service: CurrentService, response: Response
) -> OwnOversight:
    """Return the figures of the officer who asks, and of nobody else."""
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        cases = list_reviewed(session, officer=officer.name)
    return OwnOversight(
        figures=measure(cases),
        confirmed_in_a_row=confirmed_in_a_row(
            (case.lane, case.verdict) for case in reversed(cases)
        ),
        warn_after=WARN_AFTER,
    )


def warn_if_needed(session: Session, key: SecretStr, officer: str, now: datetime) -> None:
    """Record it when an officer reaches a long row, in the transaction of the decision.

    Nothing is blocked. A row that goes on is not recorded again.
    """
    cases = list_reviewed(session, officer=officer)
    confirmed = confirmed_in_a_row((case.lane, case.verdict) for case in reversed(cases))
    if confirmed == WARN_AFTER and cases[-1].lane is Lane.DECLINE_PROPOSED:
        append(
            SqlAuditLog(session),
            key,
            event_type="oversight_warning",
            payload={"officer": officer, "confirmed_in_a_row": confirmed},
            occurred_at=now,
        )


def invented_group(decision_id: UUID) -> str:
    """Give a case of the demo a label by chance, to show how such a comparison looks."""
    return INVENTED_GROUPS[decision_id.int % len(INVENTED_GROUPS)]
