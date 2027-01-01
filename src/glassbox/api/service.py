"""What the endpoints work with, prepared once when the service starts."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request
from pydantic import SecretStr
from sqlalchemy import Engine

from glassbox.config import (
    Environment,
    ReasonTexts,
    ServiceSettings,
    load_reason_texts,
    load_sample_accounts,
    load_service_settings,
)
from glassbox.domain import AccountHistory
from glassbox.modeling.bundle import Bundle, BundleError, load_bundle, require_usable
from glassbox.store import create_database_engine


@dataclass(frozen=True)
class Service:
    bundle: Bundle
    engine: Engine
    audit_key: SecretStr
    accounts: Mapping[str, AccountHistory]
    reason_texts: ReasonTexts
    demo: bool
    bundles: Path  # Where those that made earlier decisions are, too


@contextmanager
def open_service(configs: Path) -> Iterator[Service]:
    """Load the settings and the bundle, or raise an error that keeps the service from starting."""
    settings = load_service_settings(configs / "service.yaml")
    bundle = load_bundle(_bundle_folder(settings))
    demo = settings.env is Environment.DEMO
    require_usable(bundle, demo=demo)
    accounts = load_sample_accounts(configs / "sample_accounts.yaml").accounts
    reason_texts = load_reason_texts(configs.parent / "locales" / "reason_codes.yaml")
    engine = create_database_engine(settings.database_url.get_secret_value())
    try:
        yield Service(
            bundle, engine, settings.audit_key, accounts, reason_texts, demo, settings.bundle_dir
        )
    finally:
        engine.dispose()


def _bundle_folder(settings: ServiceSettings) -> Path:
    """Find the one bundle to use. Training another one must not silently change the decisions."""
    folder = settings.bundle_dir
    found = folder.iterdir() if folder.is_dir() else ()
    # A dot marks a promotion that was interrupted.
    names = sorted(path.name for path in found if not path.name.startswith("."))
    if settings.bundle_id is not None:
        # Compared with the names, so that the setting cannot point out of the folder.
        if settings.bundle_id not in names:
            raise BundleError(f"{folder}: no bundle with the name in GLASSBOX_BUNDLE_ID")
        return folder / settings.bundle_id
    if not names:
        raise BundleError(f"{folder}: no bundle. `glassbox model promote` creates one")
    if len(names) > 1:
        raise BundleError(
            f"{folder}: several bundles. Set GLASSBOX_BUNDLE_ID to one of {', '.join(names)}"
        )
    return folder / names[0]


def _get_service(request: Request) -> Service:
    service: Service = request.app.state.service
    return service


CurrentService = Annotated[Service, Depends(_get_service)]
