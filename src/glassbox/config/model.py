"""Settings of model training, read from `model.yaml`."""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from glassbox.config.files import load_yaml


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class SearchSettings(_Entry):
    """The values that the random search may combine."""

    trials: int = Field(ge=1, le=50)  # Spec section 6.2. Tuning is not where the value lies.
    num_leaves: tuple[Annotated[int, Field(ge=2)], ...] = Field(min_length=1)
    min_data_in_leaf: tuple[Annotated[int, Field(ge=1)], ...] = Field(min_length=1)
    lambda_l2: tuple[Annotated[float, Field(ge=0)], ...] = Field(min_length=1)
    feature_fraction: tuple[Annotated[float, Field(gt=0, le=1)], ...] = Field(min_length=1)
    min_gain_to_split: tuple[Annotated[float, Field(ge=0)], ...] = Field(min_length=1)


class GateLimits(_Entry):
    """What a candidate must reach before it may run: spec sections 6.3 and 6.5."""

    min_roc_auc: float = Field(ge=0.5, le=1)
    max_calibration_error: float = Field(gt=0, le=1)


class ModelSettings(_Entry):
    """How LightGBM is trained and tuned."""

    seed: int = Field(ge=0, lt=2**31)  # LightGBM stores it in 32 bits.
    learning_rate: float = Field(gt=0, le=1)
    max_rounds: int = Field(ge=1)
    early_stopping_rounds: int = Field(ge=1)
    search: SearchSettings
    gates: GateLimits


def load_model_settings(path: Path) -> ModelSettings:
    """Read and check the training settings."""
    return load_yaml(path, ModelSettings)
