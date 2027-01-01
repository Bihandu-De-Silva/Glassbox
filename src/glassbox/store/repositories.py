"""Read and write domain types.

Every function works in the transaction of the session it receives and leaves the commit to the
caller, because an application, its decision and the audit event are saved together or not at all.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, select, update
from sqlalchemy.orm import Session, aliased

from glassbox.domain import (
    AccountHistory,
    ActionKind,
    Application,
    CaseState,
    Contest,
    ContestState,
    Decision,
    Explanation,
    ReviewAction,
    ReviewedCase,
    Score,
    ScoreFlag,
    StaffAccount,
    Switch,
)
from glassbox.store.models import (
    ApplicationRow,
    ContestRow,
    DecisionRow,
    ExplanationRow,
    ReviewActionRow,
    SwitchRow,
    UserRow,
)


def add_decision(session: Session, decision: Decision) -> None:
    session.add(
        DecisionRow(
            id=decision.id,
            reference=decision.reference,
            probability=decision.score.probability,
            flags=",".join(sorted(decision.score.flags)),
            bundle_id=decision.score.bundle_id,
            lane=decision.lane,
            state=decision.state,
            policy_version=decision.policy_version,
            reviewer_id=decision.reviewer_id,
            created_at=decision.created_at,
        )
    )
    session.flush()  # A broken rule is reported here and not at the commit.


def get_decision(session: Session, reference: str) -> Decision | None:
    row = session.scalar(select(DecisionRow).where(DecisionRow.reference == reference))
    return None if row is None else _decision(row)


def get_decision_by_id(session: Session, decision_id: UUID) -> Decision | None:
    row = session.get(DecisionRow, decision_id)
    return None if row is None else _decision(row)


def move_decision(session: Session, before: Decision, after: Decision) -> bool:
    """Store the new state, but only if the case still stands where it was read.

    The condition is part of the update, so of two people who act at once only one succeeds.
    """
    result = session.execute(
        update(DecisionRow)
        .where(DecisionRow.id == before.id, DecisionRow.state == before.state)
        .values(state=after.state, reviewer_id=after.reviewer_id)
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


def _decision(row: DecisionRow) -> Decision:
    return Decision(
        id=row.id,
        reference=row.reference,
        score=Score(
            probability=row.probability,
            bundle_id=row.bundle_id,
            flags=frozenset(ScoreFlag(flag) for flag in row.flags.split(",") if flag),
        ),
        lane=row.lane,
        state=row.state,
        policy_version=row.policy_version,
        reviewer_id=row.reviewer_id,
        created_at=row.created_at,
    )


def add_application(
    session: Session,
    reference: str,
    application: Application,
    history: AccountHistory,
    *,
    access_code_hash: str,
    idempotency_key_hash: str,
    created_at: datetime,
) -> None:
    """Save what was submitted and the history it was judged on.

    The decision with the same reference must be added first.
    """
    session.add(
        ApplicationRow(
            reference=reference,
            submitted=application.model_dump(mode="json"),
            access_code_hash=access_code_hash,
            idempotency_key_hash=idempotency_key_hash,
            created_at=created_at,
            account_history=history.model_dump(mode="json"),
        )
    )
    session.flush()


def get_application(session: Session, reference: str) -> Application | None:
    """Return what was submitted, or nothing if it is unknown or has been erased."""
    row = session.get(ApplicationRow, reference)
    return None if row is None else Application.model_validate(row.submitted)


def get_account_history(session: Session, reference: str) -> AccountHistory | None:
    """Return the history the decision was based on, or nothing if it has been erased."""
    row = session.get(ApplicationRow, reference)
    # Through JSON, where a list may stand for the tuple of months
    return None if row is None else AccountHistory.model_validate(row.account_history)


def get_access_code_hash(session: Session, reference: str) -> str | None:
    """Return the hash, or nothing if the application is unknown or has been erased."""
    return session.scalar(
        select(ApplicationRow.access_code_hash).where(ApplicationRow.reference == reference)
    )


def get_submission(
    session: Session, idempotency_key_hash: str
) -> tuple[Application, Decision] | None:
    """Return what an earlier request with this key submitted, and the decision it received."""
    row = session.scalar(
        select(ApplicationRow).where(ApplicationRow.idempotency_key_hash == idempotency_key_hash)
    )
    if row is None:
        return None
    decision = get_decision(session, row.reference)
    if decision is None:
        raise LookupError(f"{row.reference} has an application but no decision")
    return Application.model_validate(row.submitted), decision


def add_explanation(
    session: Session, reference: str, explanation: Explanation, *, created_at: datetime
) -> None:
    """Save why a decision came out as it did. The application must be added first."""
    session.add(
        ExplanationRow(
            reference=reference, created_at=created_at, **explanation.model_dump(mode="json")
        )
    )
    session.flush()


def get_explanation(session: Session, reference: str) -> Explanation | None:
    """Return the explanation, or nothing if there is none or it has been erased."""
    row = session.get(ExplanationRow, reference)
    if row is None:
        return None
    return Explanation.model_validate({name: getattr(row, name) for name in _EXPLANATION_FIELDS})


_EXPLANATION_FIELDS = tuple(Explanation.model_fields)


def add_staff_account(session: Session, account: StaffAccount, *, created_at: datetime) -> None:
    session.add(UserRow(created_at=created_at, **account.model_dump(mode="json")))
    session.flush()


def get_staff_account(session: Session, username: str) -> StaffAccount | None:
    row = session.get(UserRow, username)
    return None if row is None else _staff_account(row)


def list_staff_accounts(session: Session) -> list[StaffAccount]:
    rows = session.scalars(select(UserRow).order_by(UserRow.username))
    return [_staff_account(row) for row in rows]


def update_staff_account(session: Session, account: StaffAccount) -> None:
    """Store everything about an account that exists."""
    values = account.model_dump(mode="json", exclude={"username"})
    session.execute(update(UserRow).where(UserRow.username == account.username).values(**values))


def _staff_account(row: UserRow) -> StaffAccount:
    return StaffAccount.model_validate({name: getattr(row, name) for name in _STAFF_FIELDS})


_STAFF_FIELDS = tuple(StaffAccount.model_fields)


def add_review_action(session: Session, action: ReviewAction) -> None:
    session.add(ReviewActionRow(**dict(action)))
    session.flush()


def get_review_actions(session: Session, decision_id: UUID) -> list[ReviewAction]:
    """Return what people thought and decided about a case, in order."""
    rows = session.scalars(
        select(ReviewActionRow)
        .where(ReviewActionRow.decision_id == decision_id)
        .order_by(ReviewActionRow.id)
    )
    names = ReviewAction.model_fields
    return [
        ReviewAction.model_validate({name: getattr(row, name) for name in names}) for row in rows
    ]


def add_contest(session: Session, contest: Contest) -> None:
    session.add(ContestRow(**dict(contest)))
    session.flush()


def get_contest(session: Session, decision_id: UUID) -> Contest | None:
    row = session.get(ContestRow, decision_id)
    return None if row is None else _contest(row)


def close_contest(
    session: Session, decision_id: UUID, *, officer: str, state: ContestState, now: datetime
) -> bool:
    """Record who decided the contest. Return False if somebody else was faster."""
    result = session.execute(
        update(ContestRow)
        .where(ContestRow.decision_id == decision_id, ContestRow.state == ContestState.WAITING)
        .values(state=state, second_officer=officer, decided_at=now)
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


def list_waiting(session: Session) -> list[tuple[Decision, Contest | None]]:
    """Return every case that waits for a person, with the contest if there is one."""
    rows = session.execute(
        select(DecisionRow, ContestRow)
        .outerjoin(ContestRow, ContestRow.decision_id == DecisionRow.id)
        .where(DecisionRow.state.in_([CaseState.IN_REVIEW, CaseState.CONTESTED]))
    )
    return [(_decision(case), _contest(contest) if contest else None) for case, contest in rows]


def _contest(row: ContestRow) -> Contest:
    return Contest.model_validate({name: getattr(row, name) for name in Contest.model_fields})


def list_decisions(session: Session, *, reference: str | None, limit: int) -> list[Decision]:
    """Return the one with this reference, or the latest ones."""
    statement = select(DecisionRow).order_by(DecisionRow.created_at.desc(), DecisionRow.reference)
    if reference is not None:
        statement = statement.where(DecisionRow.reference == reference)
    return [_decision(row) for row in session.scalars(statement.limit(limit))]


def list_reviewed(session: Session, *, officer: str | None = None) -> list[ReviewedCase]:
    """Return what people have decided, the oldest first, of one officer or of all."""
    view = aliased(ReviewActionRow)
    statement = (
        select(ReviewActionRow, DecisionRow.lane, view.verdict)
        .join(DecisionRow, DecisionRow.id == ReviewActionRow.decision_id)
        .outerjoin(
            view,
            and_(
                view.decision_id == ReviewActionRow.decision_id,
                view.stage == ReviewActionRow.stage,
                view.officer == ReviewActionRow.officer,
                view.kind == ActionKind.PRELIMINARY,
            ),
        )
        .where(ReviewActionRow.kind == ActionKind.DECISION)
        .order_by(ReviewActionRow.id)
    )
    if officer is not None:
        statement = statement.where(ReviewActionRow.officer == officer)
    return [
        ReviewedCase(
            decision_id=action.decision_id,
            lane=lane,
            officer=action.officer,
            verdict=action.verdict,
            preliminary=preliminary,
            seconds=action.seconds,
            decided_at=action.created_at,
        )
        for action, lane, preliminary in session.execute(statement)
    ]


def add_switch(session: Session, switch: Switch) -> None:
    session.add(SwitchRow(**switch.model_dump()))
    session.flush()


def get_switch(session: Session) -> Switch | None:
    """Return the present position of the emergency stop. Nothing means that it is unknown."""
    row = session.scalar(select(SwitchRow).order_by(SwitchRow.id.desc()).limit(1))
    if row is None:
        return None
    return Switch.model_validate({name: getattr(row, name) for name in Switch.model_fields})
