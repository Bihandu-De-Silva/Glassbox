"""Limits of the fairness gate, read from `fairness.yaml`."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from glassbox.config.files import load_yaml


class FairnessLimits(BaseModel):
    """Spec section 9.4. There is no default, so none can be left out without notice."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    equal_opportunity_difference_max: float = Field(gt=0, lt=1)
    calibration_gap_max: float = Field(gt=0, lt=1)
    max_regression_vs_active: float = Field(ge=0, lt=1)
    approval_ratio_warn_below: float = Field(gt=0, le=1)


def load_fairness_limits(path: Path) -> FairnessLimits:
    """Read and check `configs/fairness.yaml`."""
    return load_yaml(path, FairnessLimits)
