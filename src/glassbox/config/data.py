"""Settings of data preparation, read from `data.yaml`."""

import math
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from glassbox.config.files import load_yaml

Share = Annotated[float, Field(gt=0, lt=1)]
type Split = Literal["train", "valid", "calib", "policy", "test"]


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class DataSource(_Entry):
    """One raw file, and the folder that receives everything made from it."""

    file: Path
    folder: Path
    # Left out for a file that may change, such as a synthetic one
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    how_to_get: str = Field(min_length=1)


class SplitSettings(_Entry):
    """The five splits. Each name stands for one use, so none can be added or left out."""

    seed: int = Field(ge=0)
    shares: dict[Split, Share]

    @model_validator(mode="after")
    def _shares_cover_every_row(self) -> Self:
        if len(self.shares) != 5 or not math.isclose(sum(self.shares.values()), 1):
            raise ValueError("shares must list all five splits and add up to 1")
        return self


class DataSettings(_Entry):
    sources: dict[str, DataSource] = Field(min_length=1)
    splits: SplitSettings

    def source(self, name: str) -> DataSource:
        """Return one source, or an error that lists the names."""
        if name not in self.sources:
            known = ", ".join(self.sources)
            raise ValueError(f"{name}: no such source. Choose one of {known}.")
        return self.sources[name]


def load_data_settings(path: Path) -> DataSettings:
    """Read and check the data settings."""
    return load_yaml(path, DataSettings)
