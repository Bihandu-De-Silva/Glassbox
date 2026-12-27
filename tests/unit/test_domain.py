"""Domain types refuse values that would break a rule of the project."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from glassbox.domain import (
    Application,
    CaseState,
    Counterfactual,
    Decision,
    Lane,
    Score,
    ScoreFlag,
)

APPLICATION = {
    "contract_type": "cash",
    "requested_amount": 12_000,
    "annuity": 1_100,
    "income": 30_000,
}


def make_decision(**changes: Any) -> Decision:
    values = {
        "id": UUID(int=1),
        "reference": "GBX-7K2M-9QPD",
        "score": Score(probability=0.3, bundle_id="2027-02-14_a1b2c3d"),
        "lane": Lane.DECLINE_PROPOSED,
        "state": CaseState.IN_REVIEW,
        "policy_version": "1",
        "created_at": datetime(2027, 1, 1, tzinfo=UTC),
    }
    return Decision.model_validate(values | changes)


def test_application_accepts_a_job_that_starts_today() -> None:
    assert Application.model_validate(APPLICATION | {"years_employed": 0}).years_employed == 0


def test_application_accepts_missing_optional_facts() -> None:
    application = Application.model_validate(APPLICATION)

    assert application.goods_price is None
    assert application.years_employed is None


@pytest.mark.parametrize("field", ["gender", "age", "CODE_GENDER", "DAYS_BIRTH", "external_score"])
def test_application_rejects_fields_the_model_must_not_see(field: str) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        Application.model_validate(APPLICATION | {field: 1})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("requested_amount", 0),
        ("annuity", 0),
        ("income", 0),
        ("goods_price", 0),
        ("annuity", -1),
        ("income", float("nan")),
        ("goods_price", float("inf")),
        ("years_employed", -0.5),
        ("contract_type", "lease"),
    ],
)
def test_application_rejects_impossible_values(field: str, value: object) -> None:
    with pytest.raises(ValidationError) as error:
        Application.model_validate(APPLICATION | {field: value})

    assert [e["loc"] for e in error.value.errors()] == [(field,)]


def test_error_text_does_not_repeat_personal_data() -> None:
    with pytest.raises(ValidationError) as error:
        Application.model_validate(APPLICATION | {"income": -48_213})

    assert "48213" not in str(error.value)


@pytest.mark.parametrize("probability", [-0.01, 1.01, float("nan")])
def test_score_rejects_what_is_not_a_probability(probability: float) -> None:
    with pytest.raises(ValidationError):
        Score(probability=probability, bundle_id="b")


@pytest.mark.parametrize("probability", [0, 1])
def test_score_accepts_both_ends_of_the_range(probability: float) -> None:
    assert Score(probability=probability, bundle_id="b").probability == probability


def test_score_serialises_flags_in_a_stable_order() -> None:
    score = Score(probability=0.1, bundle_id="b", flags=frozenset(ScoreFlag))

    assert score.model_dump(mode="json")["flags"] == ["data_quality", "out_of_distribution"]


@pytest.mark.parametrize(
    "state", [CaseState.FINAL_DECLINED, CaseState.CONTESTED, CaseState.FINAL_UPHELD]
)
@pytest.mark.parametrize("lane", list(Lane))
def test_decline_without_reviewer_is_rejected(lane: Lane, state: CaseState) -> None:
    with pytest.raises(ValidationError, match="requires a reviewer"):
        make_decision(lane=lane, state=state)

    assert make_decision(lane=lane, state=state, reviewer_id="officer-1").state is state


def test_only_the_automatic_lane_is_approved_without_a_reviewer() -> None:
    approved = CaseState.FINAL_APPROVED

    assert make_decision(lane=Lane.AUTO_APPROVE, state=approved).reviewer_id is None
    for lane in (Lane.BORDERLINE, Lane.DECLINE_PROPOSED):
        with pytest.raises(ValidationError, match="requires a reviewer"):
            make_decision(lane=lane, state=approved)


@pytest.mark.parametrize("flag", list(ScoreFlag))
def test_flagged_score_is_never_approved_automatically(flag: ScoreFlag) -> None:
    score = Score(probability=0.01, bundle_id="b", flags=frozenset({flag}))

    with pytest.raises(ValidationError, match="flagged score"):
        make_decision(score=score, lane=Lane.AUTO_APPROVE)
    assert make_decision(score=score, lane=Lane.BORDERLINE).lane is Lane.BORDERLINE


def test_copying_a_decision_cannot_bypass_the_reviewer_rule() -> None:
    decision = make_decision()

    with pytest.raises(ValidationError, match="requires a reviewer"):
        decision.model_copy(update={"state": CaseState.FINAL_DECLINED})
    assert decision.model_copy() == decision


def test_decision_cannot_be_edited_in_place() -> None:
    with pytest.raises(ValidationError, match="frozen"):
        make_decision().state = CaseState.FINAL_APPROVED  # type: ignore[misc]


@pytest.mark.parametrize(
    ("field", "value"),
    [("created_at", datetime(2027, 1, 1)), ("reference", "GBX-1"), ("policy_version", "")],
)
def test_decision_rejects_an_ambiguous_record(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        make_decision(**{field: value})


def test_decision_survives_a_round_trip_through_json() -> None:
    decision = make_decision()

    assert Decision.model_validate_json(decision.model_dump_json()) == decision


def test_counterfactual_uses_the_public_format() -> None:
    changes = {
        "requested_amount": {"from": 12_000, "to": 8_500},
        "term_months": {"from": 24, "to": 36},
    }

    counterfactual = Counterfactual.model_validate(changes)

    assert counterfactual.model_dump() == changes


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"requested_amount": {"from": 8_500, "to": 12_000}},
        {"requested_amount": {"from": 8_500, "to": 8_500}},
        {"term_months": {"from": 24, "to": 24}},
        {"term_months": {"from": 24, "to": 24.5}},
        {"income": {"from": 30_000, "to": 40_000}},
    ],
)
def test_counterfactual_rejects_what_an_applicant_cannot_use(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Counterfactual.model_validate(changes)
