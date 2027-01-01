"""Settings of the decision policy: the assumptions, and what training derives from them."""

from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from glassbox.config.files import load_yaml

Share = Annotated[float, Field(gt=0, lt=1)]


class PolicyAssumptions(BaseModel):
    """What the owner assumes. `configs/policy.yaml` holds nothing else."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    margin: Share
    loss_given_default: Share
    borderline_share: Share  # The cases near break-even that people have time to review
    max_auto_raise: float = Field(ge=0)

    @property
    def break_even(self) -> float:
        """The probability of default at which expected margin equals expected loss."""
        return self.margin / (self.margin + self.loss_given_default)


class Derivation(BaseModel):
    """How the thresholds were found, so that somebody else can repeat it."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    split: str
    rows: int = Field(ge=1)
    share_between: float = Field(ge=0, le=1)  # The share of these rows between the thresholds


class PolicySettings(PolicyAssumptions):
    """The complete policy, as `policy.yaml` of a bundle holds it.

    The environment cannot override these values. Every decision records the policy version, so
    a threshold may only change together with the version.
    """

    version: str = Field(min_length=1)
    t_low: Share
    t_high: Share
    derivation: Derivation

    @model_validator(mode="after")
    def _thresholds_surround_break_even(self) -> Self:
        if not self.t_low <= self.break_even <= self.t_high:
            raise ValueError(
                f"t_low ({self.t_low}) and t_high ({self.t_high}) must sit either side of "
                f"break-even ({self.break_even:.3f})"
            )
        return self


def load_policy_assumptions(path: Path) -> PolicyAssumptions:
    """Read and check `configs/policy.yaml`."""
    return load_yaml(path, PolicyAssumptions)
