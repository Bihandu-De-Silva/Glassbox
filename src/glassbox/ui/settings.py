"""Settings of the pages, read in the same way as those of the service."""

from typing import Literal

from pydantic import HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class UiSettings(BaseSettings):
    """A `GLASSBOX_*` variable wins over `.env`. The audit key there is ignored."""

    model_config = SettingsConfigDict(
        env_prefix="GLASSBOX_",
        env_file=".env",
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )

    env: Literal["production", "demo"] = "production"
    api_url: HttpUrl = HttpUrl("http://127.0.0.1:8000")
