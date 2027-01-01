"""Compute a stored decision again and compare: with the audit log, and with the model of then.

A match shows that the record is true. If something needed is gone, the answer is that the
decision cannot be replayed, which is not the same as a mismatch.
"""

import math
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from glassbox.audit import append, records
from glassbox.domain import (
    AccountHistory,
    Application,
    CaseState,
    Decision,
    Explanation,
    ScoreFlag,
)
from glassbox.explain import reasons_of
from glassbox.features import find_out_of_range, to_raw_columns
from glassbox.modeling.bundle import Bundle, BundleError, load_bundle
from glassbox.policy import decide, first_action, flag_request, next_state
from glassbox.store import (
    SqlAuditLog,
    get_account_history,
    get_application,
    get_decision_by_id,
    get_explanation,
)

# The same bundle gives the same number on one machine. Another processor may round differently.
TOLERANCE = 1e-9


class ReplayOutcome(StrEnum):
    MATCH = "match"
    MISMATCH = "mismatch"
    NOT_POSSIBLE = "not_possible"


class Obstacle(StrEnum):
    """Why a decision cannot be replayed."""

    ERASED = "erased"  # The application and its history are gone, as they should be some day.
    BUNDLE_MISSING = "bundle_missing"
    BUNDLE_CHANGED = "bundle_changed"  # A file of the bundle does not match its hash.


class Aspect(StrEnum):
    """What can differ."""

    STORED_RECORD = "stored_record"  # Application, history or decision are not those of the log
    STORED_REASONS = "stored_reasons"
    PROBABILITY = "probability"
    FLAGS = "flags"
    LANE = "lane"
    POLICY_VERSION = "policy_version"
    REASONS = "reasons"


class Difference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aspect: Aspect
    recorded: str | None = Field(description="Missing where only a hash was recorded")
    computed: str | None


class Replay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_id: UUID
    outcome: ReplayOutcome
    obstacle: Obstacle | None = None
    differences: list[Difference] = Field(default_factory=list)
    bundle_id: str = Field(description="The bundle that made the decision")
    replayed_at: datetime


def replay(
    engine: Engine, key: SecretStr, bundles: Path, decision_id: UUID, *, by: str
) -> Replay | None:
    """Replay one decision and record that in the audit log. Return None if it does not exist."""
    with Session(engine) as session:
        decision = get_decision_by_id(session, decision_id)
        if decision is None:
            return None
        application = get_application(session, decision.reference)
        history = get_account_history(session, decision.reference)
        explanation = get_explanation(session, decision.reference)
        hashes = SqlAuditLog(session).payloads_of(decision_id)
    differences: list[Difference] = []
    bundle = _find_bundle(bundles, decision.score.bundle_id)
    obstacle: Obstacle | None = None
    if application is None or history is None:
        obstacle = Obstacle.ERASED
    elif isinstance(bundle, Obstacle):
        obstacle = bundle
    else:
        differences = _compare_with_log(key, hashes, decision, application, history, explanation)
        differences += _compare_with_model(bundle, decision, application, history, explanation)
    found = ReplayOutcome.MISMATCH if differences else ReplayOutcome.MATCH
    result = Replay(
        decision_id=decision_id,
        outcome=ReplayOutcome.NOT_POSSIBLE if obstacle else found,
        obstacle=obstacle,
        differences=differences,
        bundle_id=decision.score.bundle_id,
        replayed_at=datetime.now(UTC),
    )
    with Session(engine) as session, session.begin():
        append(
            SqlAuditLog(session),
            key,
            event_type="decision_replayed",
            payload={"replay": result.model_dump(mode="json"), "by": by},
            occurred_at=result.replayed_at,
            decision_id=decision_id,
        )
    return result


def original(decision: Decision) -> Decision:
    """Return the decision as the system left it, before any person acted."""
    state = next_state(CaseState.SCORED, first_action(decision.lane))
    return Decision.model_validate(decision.model_dump() | {"state": state, "reviewer_id": None})


def recorded_content(
    application: Application, history: AccountHistory, decision: Decision
) -> dict[str, object]:
    """Say what the audit log hashes for a new decision. Changing this breaks every replay."""
    return {
        "application": application.model_dump(mode="json"),
        "account_history": history.model_dump(mode="json"),
        "decision": decision.model_dump(mode="json"),
    }


def _find_bundle(bundles: Path, name: str) -> Bundle | Obstacle:
    # Compared with the names, so that a changed record cannot point out of the folder.
    if not bundles.is_dir() or name not in {path.name for path in bundles.iterdir()}:
        return Obstacle.BUNDLE_MISSING
    try:
        bundle = load_bundle(bundles / name)
    except (BundleError, ValueError, OSError):
        return Obstacle.BUNDLE_CHANGED
    return bundle if bundle.manifest.bundle_id == name else Obstacle.BUNDLE_CHANGED


def _compare_with_log(
    key: SecretStr,
    hashes: dict[str, list[str]],
    decision: Decision,
    application: Application,
    history: AccountHistory,
    explanation: Explanation | None,
) -> list[Difference]:
    """Find out whether what is stored now is what the audit log has seen."""
    differences = []
    content = recorded_content(application, history, original(decision))
    if not _recorded(key, hashes, "decision_recorded", content):
        differences.append(Difference(aspect=Aspect.STORED_RECORD, recorded=None, computed=None))
    if explanation is not None:
        reasons: dict[str, object] = {"explanation": explanation.model_dump(mode="json")}
        if not _recorded(key, hashes, "explanation_recorded", reasons):
            differences.append(
                Difference(aspect=Aspect.STORED_REASONS, recorded=None, computed=None)
            )
    return differences


def _recorded(
    key: SecretStr, hashes: dict[str, list[str]], event_type: str, payload: dict[str, object]
) -> bool:
    return any(records(key, payload_hmac, payload) for payload_hmac in hashes.get(event_type, []))


def _compare_with_model(
    bundle: Bundle,
    decision: Decision,
    application: Application,
    history: AccountHistory,
    explanation: Explanation | None,
) -> list[Difference]:
    """Decide again with the same model and policy, and list what comes out differently."""
    raw = to_raw_columns([history])
    if find_out_of_range(raw, bundle.model.registry):
        nothing = Difference(
            aspect=Aspect.PROBABILITY, recorded=f"{decision.score.probability:.6f}", computed=None
        )
        return [nothing]
    [value], [unusual] = bundle.score(raw)
    probability = float(value)
    flags = unusual | flag_request(application, history.current_limit, bundle.policy)
    # The emergency stop is a fact of that day, and no result of the model or the policy.
    flags |= decision.score.flags & {ScoreFlag.PAUSED}
    lane = decide(probability, flags, bundle.policy)
    pairs = [
        (Aspect.FLAGS, _join(decision.score.flags), _join(flags)),
        (Aspect.LANE, decision.lane.value, lane.value),
        (Aspect.POLICY_VERSION, decision.policy_version, bundle.policy.version),
    ]
    if explanation is not None:
        stored = [reason.code.value for reason in explanation.reasons]
        now = [reason.code.value for reason in reasons_of(raw, bundle.model)]
        pairs.append((Aspect.REASONS, ", ".join(stored), ", ".join(now)))
    differences = [
        Difference(aspect=aspect, recorded=recorded, computed=computed)
        for aspect, recorded, computed in pairs
        if recorded != computed
    ]
    if not math.isclose(probability, decision.score.probability, abs_tol=TOLERANCE):
        first = Difference(
            aspect=Aspect.PROBABILITY,
            recorded=f"{decision.score.probability:.6f}",
            computed=f"{probability:.6f}",
        )
        differences.insert(0, first)
    return differences


def _join(flags: frozenset[object]) -> str:
    return ", ".join(sorted(str(flag) for flag in flags))
