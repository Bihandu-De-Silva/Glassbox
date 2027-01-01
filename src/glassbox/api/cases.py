"""Move a case from one state to the next, and record it."""

from collections.abc import Sequence
from datetime import datetime
from http import HTTPStatus

from pydantic import SecretStr
from sqlalchemy.orm import Session

from glassbox.api.problems import ProblemError
from glassbox.audit import append
from glassbox.domain import ActionKind, CaseState, Decision, Lane, ReviewAction, Stage, Verdict
from glassbox.policy import Action, next_state
from glassbox.store import SqlAuditLog, move_decision


class CaseMovedError(RuntimeError):
    """Somebody else has moved the case since it was read."""


def take_step(
    session: Session, key: SecretStr, decision: Decision, action: Action, *, by: str, now: datetime
) -> Decision:
    """Take one step, in the transaction of the caller. `by` names who takes it.

    The first person who decides is the reviewer of the case, and stays it when it is contested.
    """
    reviewer = by if action in (Action.APPROVE, Action.DECLINE) else decision.reviewer_id
    moved = Decision.model_validate(
        decision.model_dump()
        | {"state": next_state(decision.state, action), "reviewer_id": reviewer}
    )
    if not move_decision(session, decision, moved):
        raise CaseMovedError(decision.reference)
    append(
        SqlAuditLog(session),
        key,
        event_type="state_changed",
        payload={"action": action, "from": decision.state, "to": moved.state, "by": by},
        occurred_at=now,
        decision_id=decision.id,
    )
    return moved


def stage_of(decision: Decision, actions: Sequence[ReviewAction]) -> Stage:
    """Say whether this is the first look at the case, or the second after it was contested."""
    contested = decision.state in (CaseState.CONTESTED, CaseState.FINAL_UPHELD)
    again = contested or any(action.stage is Stage.CONTEST for action in actions)
    return Stage.CONTEST if again else Stage.FIRST


def is_waiting(decision: Decision) -> bool:
    return decision.state in (CaseState.IN_REVIEW, CaseState.CONTESTED)


def own_view(decision: Decision, actions: Sequence[ReviewAction], officer: str) -> Verdict | None:
    """Return what this officer thought of the case before seeing the score."""
    wanted = (ActionKind.PRELIMINARY, stage_of(decision, actions), officer)
    for action in actions:
        if (action.kind, action.stage, action.officer) == wanted:
            return action.verdict
    return None


def must_give_view(decision: Decision, actions: Sequence[ReviewAction], officer: str) -> bool:
    """Say whether this officer may not see yet what the model says about the case."""
    return (
        is_waiting(decision)
        and decision.lane is Lane.BORDERLINE
        and own_view(decision, actions, officer) is None
    )


def view_needed() -> ProblemError:
    detail = "Say what you think of this case first. The score follows after that."
    return ProblemError(HTTPStatus.CONFLICT, "preliminary_needed", detail)
