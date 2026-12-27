"""Settings of the online service, from `service.yaml` and the environment."""

from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from glassbox.config.files import ConfigError, describe, load_yaml


class Environment(StrEnum):
    """Where the service runs. Demo accounts and demo-only bundles need `demo`."""

    PRODUCTION = "production"
    DEMO = "demo"


class _ServiceFile(BaseModel):
    """What `service.yaml` holds. It has no field for a secret, so a key in it is rejected."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bundle_dir: Path
    database_url: SecretStr  # The address of a database server can contain a password.


class ServiceSettings(BaseSettings):
    """Values that differ between machines. Build them with `load_service_settings`.

    A `GLASSBOX_*` variable wins over `.env`, and `.env` wins over `service.yaml`. The audit key
    has no default, so the service cannot start with a known one.
    """

    model_config = SettingsConfigDict(
        env_prefix="GLASSBOX_",
        env_file=".env",
        extra="ignore",  # .env may hold variables for other tools.
        frozen=True,
        hide_input_in_errors=True,  # A rejected key must not end up in a log.
    )

    env: Environment = Environment.PRODUCTION
    audit_key: SecretStr = Field(min_length=32)
    bundle_dir: Path
    # Only needed when `bundle_dir` holds several. The environment sets it, not `service.yaml`.
    bundle_id: str | None = Field(default=None, min_length=1)
    database_url: SecretStr

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Put the arguments last: they carry the values of the file."""
        return env_settings, dotenv_settings, init_settings


def load_service_settings(path: Path) -> ServiceSettings:
    """Read `service.yaml`, then let the environment override it."""
    file = load_yaml(path, _ServiceFile)
    try:
        return ServiceSettings(**dict(file))
    except ValidationError as error:
        # The file has been checked, so what is wrong here comes from the environment.
        message = describe(error, "environment", lambda key: f"GLASSBOX_{key.upper()}")
        raise ConfigError(message) from None
