"""Prepared synthetic customers and quick settings, for every test that needs a trained model."""

from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from glassbox.config import (
    ModelSettings,
    load_data_settings,
    load_model_settings,
    load_reason_texts,
)
from glassbox.config.data import DataSettings, DataSource
from glassbox.data.prepare import prepare
from glassbox.data.synthetic import generate_customers, write_customers
from glassbox.modeling.bundle import Bundle, load_bundle
from glassbox.modeling.dataset import Dataset, load_dataset
from glassbox.pipeline import (
    Candidate,
    Configuration,
    read_configuration,
    train_candidate,
    write_candidate,
)
from glassbox.promotion import promote

ROOT = Path(__file__).parents[2]
CONFIGS = ROOT / "configs"
REASON_TEXTS = load_reason_texts(ROOT / "locales/reason_codes.yaml")
EXPLAINED = 6  # One explanation takes about 0.15 seconds to check.


def promote_candidate(candidate: Candidate, folder: Path) -> Path:
    """Write the bundle that a service in demo mode may load."""
    write_candidate(candidate, folder / "run")
    limits = candidate.configuration.model.gates
    return promote(
        folder / "run",
        candidate.data,
        folder / "bundles",
        limits,
        lambda _: "a test",
        texts=REASON_TEXTS,
        cases=EXPLAINED,
    )


@cache
def small_bundle() -> Bundle:
    """Return what the service would load. No test may change it."""
    with TemporaryDirectory() as folder:
        return load_bundle(promote_candidate(small_candidate(), Path(folder)))


def quick_settings() -> ModelSettings:
    """The committed settings with a short search."""
    settings = load_model_settings(CONFIGS / "model.yaml")
    return settings.model_copy(update={"search": settings.search.model_copy(update={"trials": 3})})


def quick_configuration() -> Configuration:
    committed = read_configuration(CONFIGS)
    return Configuration(
        registry_yaml=committed.registry_yaml,
        registry=committed.registry,
        assumptions=committed.assumptions,
        model=quick_settings(),
    )


def prepare_customers(folder: Path, customers: pd.DataFrame) -> Path:
    """Check, clean and split a table, and return the folder with the result."""
    file = folder / "credit_card_clients.csv"
    write_customers(customers, file)
    source = DataSource(file=file, folder=folder, how_to_get="made by a test")
    splits = load_data_settings(CONFIGS / "data.yaml").splits
    prepare(DataSettings(sources={"synthetic": source}, splits=splits), "synthetic")
    return folder


def make_dataset(folder: Path, rows: int = 6_000) -> Dataset:
    prepare_customers(folder, generate_customers(rows=rows, seed=0))
    return load_dataset(folder, quick_configuration().registry)


@cache
def small_candidate() -> Candidate:
    """Train one model for the whole run. No test may change it."""
    with TemporaryDirectory() as folder:
        prepare_customers(Path(folder), generate_customers(rows=6_000, seed=0))
        return train_candidate("synthetic", Path(folder), quick_configuration())
