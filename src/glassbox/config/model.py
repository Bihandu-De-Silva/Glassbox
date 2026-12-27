"""Settings of model training, read from `model.yaml`."""

from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from glassbox.config.files import load_yaml

Share = Annotated[float, Field(gt=0, lt=1)]


class ModelSettings(BaseModel):
    """How the rows are divided and how LightGBM is trained."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    seed: int = Field(ge=0, lt=2**31)  # LightGBM stores it in 32 bits.
    calibration_share: Share
    evaluation_share: Share
    rounds: int = Field(ge=1)
    learning_rate: float = Field(gt=0, le=1)
    num_leaves: int = Field(ge=2)
    min_data_in_leaf: int = Field(ge=1)

    @model_validator(mode="after")
    def _rows_are_left_for_training(self) -> Self:
        if self.calibration_share + self.evaluation_share >= 1:
            raise ValueError("calibration_share and evaluation_share leave no rows for training")
        return self


def load_model_settings(path: Path) -> ModelSettings:
    """Read and check the training settings."""
    return load_yaml(path, ModelSettings)
