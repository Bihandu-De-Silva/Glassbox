"""A fair and a biased model on invented customers, most of whom are kept for measuring."""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
from training import CONFIGS, quick_configuration, quick_settings

from glassbox.config import load_data_settings
from glassbox.config.data import DataSettings, DataSource
from glassbox.data.audit_vault import add_protected
from glassbox.data.columns import ID
from glassbox.data.prepare import prepare
from glassbox.data.synthetic import generate_customers, write_customers
from glassbox.modeling.dataset import Dataset, load_dataset
from glassbox.modeling.metrics import Floats
from glassbox.modeling.train import TrainingResult, train

ROWS = 100_000
FAIR, BIASED = 0.0, 0.4
# Few rows are enough to learn from. Small differences between groups need many to be seen.
_SHARES = {"train": 0.15, "valid": 0.05, "calib": 0.25, "policy": 0.5, "test": 0.05}


@dataclass(frozen=True)
class Case:
    """A model, its customers, and the gender and age of those it is measured on."""

    data: Dataset
    result: TrainingResult
    protected: pd.DataFrame

    @property
    def probability(self) -> Floats:
        return self.result.model.predict(self.data.rows("policy")[0])


@cache
def trained_with(bias_strength: float, rows: int = ROWS) -> Case:
    """Train once per run and strength. No test may change the result."""
    with TemporaryDirectory() as place:
        folder = Path(place)
        file = folder / "planted_bias.csv"
        write_customers(generate_customers(rows, 0, bias_strength), file)
        source = DataSource(file=file, folder=folder, how_to_get="made by a test")
        splits = load_data_settings(CONFIGS / "data.yaml").splits
        shares = splits.model_copy(update={"shares": _SHARES})
        prepare(DataSettings(sources={"invented": source}, splits=shares), "invented")
        data = load_dataset(folder, quick_configuration().registry)
        protected = add_protected(
            pd.DataFrame({ID: data.parts["policy"]}), folder / "vault", reason="a test"
        ).set_index(ID)
    return Case(data, train(data, quick_settings()), protected)
