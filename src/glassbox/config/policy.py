"""Settings of the decision policy, read from `policy.yaml`."""

from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from glassbox.config.files import load_yaml

Share = Annotated[float, Field(gt=0, lt=1)]


class PolicySettings(BaseModel):
    """Economic assumptions and the thresholds derived from them.

    The environment cannot override these values. Every decision records the policy version, so
    a threshold may only change together with the file that carries that version.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    version: str = Field(min_length=1)
    margin: Share
    loss_given_default: Share
    t_low: Share
    t_high: Share
    max_auto_raise: float = Field(ge=0)

    @property
    def break_even(self) -> float:
        """The probability of default at which expected margin equals expected loss."""
        return self.margin / (self.margin + self.loss_given_default)

    @model_validator(mode="after")
    def _thresholds_surround_break_even(self) -> Self:
        if not self.t_low <= self.break_even <= self.t_high:
            raise ValueError(
                f"t_low ({self.t_low}) and t_high ({self.t_high}) must sit either side of "
                f"break-even ({self.break_even:.3f})"
            )
        return self


def load_policy_settings(path: Path) -> PolicySettings:
    """Read and check a policy file, from `configs/` or from a model bundle."""
    return load_yaml(path, PolicySettings)
