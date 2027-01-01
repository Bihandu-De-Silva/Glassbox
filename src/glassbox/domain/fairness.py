"""How a model treats groups of people. Holds aggregates only, never a row."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from glassbox.domain.base import DomainModel


class Attribute(StrEnum):
    """What the groups are made from."""

    GENDER = "gender"
    AGE = "age"
    GENDER_AND_AGE = "gender_and_age"


class GroupMetric(StrEnum):
    """What is compared between groups. Approved means below break-even, before any review."""

    APPROVAL_AMONG_REPAID = "approval_among_repaid"  # Equal opportunity, the primary one
    CALIBRATION_GAP = "calibration_gap"  # Average prediction minus the share that defaulted
    APPROVAL_RATE = "approval_rate"
    DEFAULT_RATE_AMONG_APPROVED = "default_rate_among_approved"
    REVIEW_SHARE = "review_share"  # Cases that the policy sends to a person


class Interval(DomainModel):
    """A number and the interval that holds 95% of its values in resampled data."""

    value: float
    low: float
    high: float


class Group(DomainModel):
    """One group. Without metrics, it is too small to say anything reliable about it."""

    name: str
    rows: int = Field(ge=0)
    metrics: dict[GroupMetric, Interval] | None

    @property
    def suppressed(self) -> bool:
        return self.metrics is None


class Difference(DomainModel):
    """The group with the highest value of a metric, minus the one with the lowest."""

    highest: str
    lowest: str
    difference: Interval


class Comparison(DomainModel):
    """All groups of one attribute."""

    attribute: Attribute
    groups: tuple[Group, ...]
    differences: dict[GroupMetric, Difference] = Field(
        description="Empty when fewer than two groups are large enough"
    )
    approval_ratio: Interval | None = Field(
        description="Lowest approval rate as a share of the highest one"
    )

    @model_validator(mode="after")
    def _suppressed_groups_are_not_compared(self) -> Self:
        shown = {group.name for group in self.groups if not group.suppressed}
        for found in self.differences.values():
            if not {found.highest, found.lowest} <= shown:
                raise ValueError("a suppressed group cannot be compared")
        return self


class GroupMeasurement(DomainModel):
    """One model, measured on the customers of one split."""

    model_sha256: str
    source: str
    measured_on: str
    rows: int
    break_even: float
    seed: int
    too_few: dict[str, int] = Field(description="Groups that only count as part of a larger one")
    comparisons: tuple[Comparison, ...]

    def comparison(self, attribute: Attribute) -> Comparison:
        return next(one for one in self.comparisons if one.attribute is attribute)
