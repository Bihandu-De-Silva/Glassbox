"""Keep the audit chain in the `audit_events` table."""

from collections.abc import Iterator
from uuid import UUID

from sqlalchemy import exists, false, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from glassbox.domain import AuditEvent
from glassbox.store.models import AuditEventRow

# Columns and not the class, because a session may answer with an object it already holds.
_COLUMNS = AuditEventRow.__table__.columns


class SqlAuditLog:
    """The log that `glassbox.audit` writes to and checks, in the transaction of a session."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def last_for_update(self) -> AuditEvent | None:
        """Return the newest event, and make other writers wait until the transaction ends."""
        # SQLite lets one transaction write at a time. An update that matches no row takes that
        # turn before reading. If the transaction has already read something, and another one has
        # written since, SQLite refuses with "database is locked" and the caller has to start over.
        self._session.execute(update(AuditEventRow).where(false()).values(type=""))
        sequence = self._session.scalar(select(func.max(AuditEventRow.sequence)))
        if sequence is None:
            return None
        event = self._read(sequence)
        if event is None:
            raise ValueError(f"audit entry {sequence} cannot be read, so nothing can follow it")
        return event

    def add(self, event: AuditEvent) -> None:
        """Store an event at its own position, or fail if that is taken."""
        self._session.add(AuditEventRow(**dict(event)))
        self._session.flush()

    def events(self) -> Iterator[tuple[int, AuditEvent | None]]:
        """Return every sequence number in order, with nothing for an entry that is unreadable."""
        statement = select(AuditEventRow.sequence).order_by(AuditEventRow.sequence)
        for sequence in self._session.scalars(statement).all():
            yield sequence, self._read(sequence)

    def events_of(self, decision_id: UUID) -> list[AuditEvent]:
        """Return the events of one decision in order, without any that cannot be read."""
        statement = (
            select(AuditEventRow.sequence)
            .where(AuditEventRow.decision_id == decision_id)
            .order_by(AuditEventRow.sequence)
        )
        events = [self._read(sequence) for sequence in self._session.scalars(statement).all()]
        return [event for event in events if event is not None]

    def payloads_of(self, decision_id: UUID) -> dict[str, list[str]]:
        """Return the keyed hashes of what was recorded about a decision, by type of event."""
        hashes: dict[str, list[str]] = {}
        for event in self.events_of(decision_id):
            hashes.setdefault(event.type, []).append(event.payload_hmac)
        return hashes

    def _read(self, sequence: int) -> AuditEvent | None:
        """Read one entry, or return nothing if it holds what this class would not have written."""
        try:
            row = self._session.execute(
                select(*_COLUMNS).where(AuditEventRow.sequence == sequence)
            ).one()
            event = AuditEvent.model_validate(dict(row._mapping))
        except (ArithmeticError, TypeError, ValueError, OperationalError):
            return None
        # Another spelling of the same value, such as an ID in capitals, would hide the entry from
        # a search for its decision. So a search for exactly these values has to find it.
        same = (column.is_not_distinct_from(getattr(event, column.name)) for column in _COLUMNS)
        return event if self._session.scalar(select(exists().where(*same))) else None
