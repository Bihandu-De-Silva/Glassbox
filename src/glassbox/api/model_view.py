"""Show auditors the active model: how good it is, how it treats groups, and who let it in.

Everything comes from the bundle, where it was measured offline. The service computes no metric
and knows neither the gender nor the age of anybody.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field

from glassbox.api.permissions import CurrentStaff
from glassbox.api.problems import Problem
from glassbox.api.service import CurrentService
from glassbox.domain import FairnessReport, GateResult, Interval, Lane

router = APIRouter(prefix="/v1/model")


class LaneShare(BaseModel):
    lane: Lane
    share: float
    default_rate: Interval | None = Field(description="Missing in a lane without any case")


class Step(BaseModel):
    """One tenth of the customers, ordered by their predicted risk."""

    predicted: float
    observed: Interval
    rows: int


class GateView(BaseModel):
    """One check that the model had to pass."""

    name: str
    value: str
    limit: str
    result: GateResult


class ModelView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bundle_id: str
    policy_version: str
    created_at: datetime
    source: str = Field(description="`real` or `synthetic` customers")
    measured_on: str
    rows: int
    promoted_at: datetime
    rationale: str
    warnings_accepted_because: str | None
    demo_only: bool
    gates: list[GateView]
    performance: dict[str, Interval]
    gain_over_logistic_regression: dict[str, Interval]
    lanes: list[LaneShare]
    approve_below: float
    propose_decline_from: float
    break_even: float
    reliability: list[Step]
    fairness: FairnessReport


@router.get(
    "",
    summary="See the active model",
    responses={
        401: {"model": Problem, "description": "The token is missing, wrong or expired"},
        403: {"model": Problem, "description": "Only an auditor may do this"},
    },
)
def show_model(auditor: CurrentStaff, service: CurrentService, response: Response) -> ModelView:
    """Return aggregates only, as they were when the model was promoted."""
    response.headers["Cache-Control"] = "no-store"
    bundle = service.bundle
    promotion, fairness = bundle.manifest.promotion, bundle.fairness
    if promotion is None or fairness is None:  # The service does not start with such a bundle.
        raise RuntimeError("the active bundle was never promoted")
    metrics = bundle.metrics
    return ModelView(
        bundle_id=bundle.manifest.bundle_id,
        policy_version=bundle.policy.version,
        created_at=bundle.manifest.created_at,
        source=metrics["source"],
        measured_on=metrics["measured_on"],
        rows=metrics["rows"],
        promoted_at=promotion.promoted_at,
        rationale=promotion.rationale,
        warnings_accepted_because=promotion.acknowledgement,
        demo_only=promotion.demo_only,
        gates=[GateView(**gate.model_dump()) for gate in promotion.gates],
        performance=metrics["ladder"]["lightgbm"],
        gain_over_logistic_regression=metrics["gain_over_logistic_regression"],
        lanes=[_lane(lane, metrics["lanes"][lane]) for lane in Lane if lane in metrics["lanes"]],
        approve_below=bundle.policy.t_low,
        propose_decline_from=bundle.policy.t_high,
        break_even=bundle.policy.break_even,
        reliability=metrics["reliability"],
        fairness=fairness,
    )


def _lane(lane: Lane, measured: Mapping[str, Any]) -> LaneShare:
    return LaneShare(lane=lane, share=measured["share"], default_rate=measured.get("default_rate"))
