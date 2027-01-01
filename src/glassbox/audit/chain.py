"""Write events so that a later change to any of them can be detected.

    hash = HMAC(key, previous hash + canonical event)

Without the key nobody can compute a hash that fits. Somebody with the key and the database file
could rebuild the whole chain, and anybody with the file can remove its end. Only an anchor that is
stored elsewhere reveals those two.
"""

import hmac
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Self
from uuid import UUID

from pydantic import SecretStr

from glassbox.audit.canonical import canonical_bytes
from glassbox.domain import AuditEvent

BEFORE_THE_FIRST = "0" * 64


class AuditLog(Protocol):
    """Where the events are kept. `glassbox.store` has the implementation."""

    def last_for_update(self) -> AuditEvent | None:
        """Return the newest event, and make other writers wait until the transaction ends."""

    def add(self, event: AuditEvent) -> None:
        """Store an event at its own position, or fail if that is taken."""

    def events(self) -> Iterable[tuple[int, AuditEvent | None]]:
        """Return every sequence number in order, with nothing for an entry that is unreadable."""


@dataclass(frozen=True)
class Anchor:
    """The number and hash of one entry. Stored elsewhere, it proves the log up to that entry."""

    sequence: int
    hash: str

    @classmethod
    def parse(cls, text: str) -> Self:
        match = re.fullmatch(r"([1-9][0-9]{0,18}):([0-9a-f]{64})", text)
        if match is None:
            raise ValueError("an anchor is a number, a colon and 64 hexadecimal digits")
        return cls(int(match[1]), match[2])

    def __str__(self) -> str:
        return f"{self.sequence}:{self.hash}"


@dataclass(frozen=True)
class BrokenEntry:
    sequence: int
    reason: str


@dataclass(frozen=True)
class Verification:
    """The result of checking a log. It passed if nothing is broken."""

    last: Anchor | None  # The last entry that is in order
    broken: BrokenEntry | None


def append(
    log: AuditLog,
    key: SecretStr,
    *,
    event_type: str,
    payload: Mapping[str, object],
    occurred_at: datetime,
    decision_id: UUID | None = None,
) -> AuditEvent:
    """Add an event to the end of the chain, in the transaction of the caller.

    Only a keyed hash of the payload is kept, so it may contain personal content.
    """
    previous = log.last_for_update()
    content = {
        "sequence": previous.sequence + 1 if previous else 1,
        "type": event_type,
        "decision_id": decision_id,
        "occurred_at": occurred_at,
        "payload_hmac": _keyed_hash(key, canonical_bytes(payload)),
    }
    previous_hash = previous.hash if previous else BEFORE_THE_FIRST
    event = AuditEvent.model_validate(
        content | {"previous_hash": previous_hash, "hash": _link(key, previous_hash, content)}
    )
    log.add(event)
    return event


def records(key: SecretStr, payload_hmac: str, payload: Mapping[str, object]) -> bool:
    """Say whether this content is the one that an event was written about."""
    return hmac.compare_digest(payload_hmac, _keyed_hash(key, canonical_bytes(payload)))


def verify(log: AuditLog, key: SecretStr, anchor: Anchor | None = None) -> Verification:
    """Follow the chain from its first entry, and stop at the first one that is not in order.

    Without an anchor, a log whose end was removed looks like a shorter log that is in order.
    """
    last: Anchor | None = None
    for sequence, event in log.events():
        expected = last.sequence + 1 if last else 1
        if sequence != expected:
            reason = "it is missing" if sequence > expected else "the log starts at entry 1"
            return Verification(last, BrokenEntry(min(sequence, expected), reason))
        if event is None:
            reason = "it was changed into something that cannot be read"
            return Verification(last, BrokenEntry(sequence, reason))
        if problem := _problem(event, key, last.hash if last else BEFORE_THE_FIRST):
            return Verification(last, BrokenEntry(sequence, problem))
        if anchor and anchor.sequence == sequence and anchor.hash != event.hash:
            reason = "it is not the entry that was anchored, so the chain was rebuilt"
            return Verification(last, BrokenEntry(sequence, reason))
        last = Anchor(sequence, event.hash)

    end = last.sequence if last else 0
    if anchor and anchor.sequence > end:
        reason = f"it is missing, although entry {anchor.sequence} was anchored"
        return Verification(last, BrokenEntry(end + 1, reason))
    return Verification(last, None)


def _problem(event: AuditEvent, key: SecretStr, previous_hash: str) -> str | None:
    if event.previous_hash != previous_hash:
        return "it does not follow the entry before it"
    content = event.model_dump(exclude={"previous_hash", "hash"})
    if not hmac.compare_digest(event.hash, _link(key, previous_hash, content)):
        return "it was changed, or written with another key"
    return None


def _link(key: SecretStr, previous_hash: str, content: Mapping[str, object]) -> str:
    # The hash before it always has 64 characters, so it is clear where the event begins. It also
    # keeps the hash of an event apart from the hash of a payload, which starts with a brace.
    return _keyed_hash(key, previous_hash.encode() + canonical_bytes(content))


def _keyed_hash(key: SecretStr, message: bytes) -> str:
    return hmac.digest(key.get_secret_value().encode(), message, "sha256").hex()
