"""The tables of spec section 11.3 that exist so far.

The migrations build the database and these classes describe it. A test compares the two, so a
change here needs a new migration. The triggers on `audit_events` are only in the migration.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Dialect,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from glassbox.domain import (
    ActionKind,
    CaseState,
    Category,
    ContestState,
    Lane,
    Outcome,
    Stage,
    Verdict,
)


class UtcDateTime(TypeDecorator[datetime]):
    """A moment in UTC. SQLite does not keep the time zone, so it is added again on reading."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("a stored time needs a time zone")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _one_of(values: type[StrEnum], name: str) -> Enum:
    """Text with a `CHECK`, because SQLite has no enum type and PostgreSQL's is hard to change."""
    return Enum(
        values,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda enum: [member.value for member in enum],
    )


class Base(DeclarativeBase):
    # Every constraint gets a name, so that a later migration can change it.
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        }
    )


class DecisionRow(Base):
    """What was decided and by which model, policy and person. Holds no personal content."""

    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint("probability >= 0 AND probability <= 1", name="probability_in_range"),
        # `IS NOT NULL` is needed: a CHECK also passes when its result is unknown.
        CheckConstraint(
            "state NOT IN ('final_declined', 'contested', 'final_upheld')"
            " OR (reviewer_id IS NOT NULL AND reviewer_id <> '')",
            name="decline_needs_reviewer",
        ),
        CheckConstraint(
            "state <> 'final_approved' OR lane = 'auto_approve'"
            " OR (reviewer_id IS NOT NULL AND reviewer_id <> '')",
            name="approval_needs_reviewer",
        ),
        CheckConstraint("lane <> 'auto_approve' OR flags = ''", name="flagged_needs_person"),
        # What a contest refers to
        Index("ix_decisions_id_reviewer_id", "id", "reviewer_id", unique=True),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(13), unique=True)
    probability: Mapped[float]
    # Sorted and separated by commas. Text and not JSON, so that the CHECK works everywhere.
    flags: Mapped[str] = mapped_column(String(255))
    bundle_id: Mapped[str] = mapped_column(String(255))
    lane: Mapped[Lane] = mapped_column(_one_of(Lane, "lane"))
    state: Mapped[CaseState] = mapped_column(_one_of(CaseState, "state"))
    policy_version: Mapped[str] = mapped_column(String(255))
    reviewer_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ApplicationRow(Base):
    """What the applicant submitted, and the account history the decision was based on.

    This table and `explanations` hold personal content.

    It points at the decision and not the other way round. A row can therefore be erased without
    touching the decision or the audit events, and no application exists without a decision.
    """

    __tablename__ = "applications"

    reference: Mapped[str] = mapped_column(
        String(13), ForeignKey("decisions.reference"), primary_key=True
    )
    submitted: Mapped[dict[str, Any]] = mapped_column(JSON)
    access_code_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    # Finds the first result when a request is repeated. The key itself would give access to it.
    idempotency_key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    account_history: Mapped[dict[str, Any]] = mapped_column(JSON)


class ExplanationRow(Base):
    """Why a decision came out as it did. It tells much about a person, so it can be erased.

    It belongs to the application: erasing that one erases this too.
    """

    __tablename__ = "explanations"

    reference: Mapped[str] = mapped_column(
        String(13), ForeignKey("applications.reference", ondelete="CASCADE"), primary_key=True
    )
    contributions: Mapped[dict[str, Any]] = mapped_column(JSON)
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    outcome: Mapped[Outcome] = mapped_column(_one_of(Outcome, "outcome"))
    alternatives: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    latest_status_decides: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ReviewActionRow(Base):
    """What an officer thought before seeing the score, or decided. The database refuses changes.

    Two people cannot both decide the same case, and nobody can give a second preliminary view.
    """

    __tablename__ = "review_actions"
    __table_args__ = (
        CheckConstraint(
            "kind <> 'decision' OR (category IS NOT NULL AND rationale IS NOT NULL"
            " AND trim(rationale) <> '')",
            name="decision_is_justified",
        ),
        UniqueConstraint("decision_id", "stage", "kind", "officer"),
        Index(
            "one_decision_per_stage",
            "decision_id",
            "stage",
            unique=True,
            sqlite_where=text("kind = 'decision'"),
            postgresql_where=text("kind = 'decision'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    decision_id: Mapped[UUID] = mapped_column(ForeignKey("decisions.id"))
    stage: Mapped[Stage] = mapped_column(_one_of(Stage, "stage"))
    kind: Mapped[ActionKind] = mapped_column(_one_of(ActionKind, "kind"))
    officer: Mapped[str] = mapped_column(String(32))
    verdict: Mapped[Verdict] = mapped_column(_one_of(Verdict, "verdict"))
    category: Mapped[Category | None] = mapped_column(_one_of(Category, "category"))
    rationale: Mapped[str | None] = mapped_column(Text)
    seconds: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ContestRow(Base):
    """An applicant's request for a second look. Its statement is personal and can be erased."""

    __tablename__ = "contests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["decision_id", "first_officer"], ["decisions.id", "decisions.reviewer_id"]
        ),
        CheckConstraint("second_officer <> first_officer", name="second_officer_is_another"),
        CheckConstraint(
            "(state = 'waiting') = (second_officer IS NULL)"
            " AND (state = 'waiting') = (decided_at IS NULL)",
            name="decided_by_somebody",
        ),
    )

    decision_id: Mapped[UUID] = mapped_column(primary_key=True)
    statement: Mapped[str] = mapped_column(Text)
    state: Mapped[ContestState] = mapped_column(_one_of(ContestState, "state"))
    first_officer: Mapped[str] = mapped_column(String(255))
    second_officer: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class UserRow(Base):
    """A staff account. An applicant has none: the reference and the access code are enough."""

    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('officer', 'auditor', 'admin')", name="staff"),)

    username: Mapped[str] = mapped_column(String(32), primary_key=True)
    role: Mapped[str] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(255))
    disabled: Mapped[bool]
    demo: Mapped[bool]
    token_version: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class SwitchRow(Base):
    """One use of the emergency stop. The latest row counts, and the database refuses changes."""

    __tablename__ = "auto_approval_switch"
    __table_args__ = (CheckConstraint("trim(reason) <> ''", name="reason_is_given"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    paused: Mapped[bool]
    reason: Mapped[str] = mapped_column(Text)
    changed_by: Mapped[str] = mapped_column(String(255))
    changed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AuditEventRow(Base):
    """One link of the audit chain. The database refuses to change or delete it."""

    __tablename__ = "audit_events"

    # Set by the writer and not by the database: two events cannot take the same position.
    sequence: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    type: Mapped[str] = mapped_column(String(64))
    # Empty for an event that is not about one decision, such as the emergency stop
    decision_id: Mapped[UUID | None] = mapped_column(ForeignKey("decisions.id"))
    # Keyed hash of the content, never the content itself
    payload_hmac: Mapped[str] = mapped_column(String(64))
    previous_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime)
