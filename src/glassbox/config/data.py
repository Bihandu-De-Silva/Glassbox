"""Settings of data preparation, read from `data.yaml`."""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from glassbox.config.files import load_yaml


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class DataSource(_Entry):
    """One raw file, and the folder that receives everything made from it."""

    file: Path
    folder: Path
    # Left out for a file that may change, such as a synthetic one
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    how_to_get: str = Field(min_length=1)


class DataSettings(_Entry):
    sources: dict[str, DataSource] = Field(min_length=1)


def load_data_settings(path: Path) -> DataSettings:
    """Read and check the data settings."""
    return load_yaml(path, DataSettings)
