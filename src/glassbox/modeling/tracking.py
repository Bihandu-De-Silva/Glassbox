"""Record experiments in MLflow, in a file on this machine: spec section 16.2.

The bundle is what runs. MLflow only remembers what was tried.
"""

import logging
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from glassbox.data.records import git_state
from glassbox.modeling.dataset import Dataset
from glassbox.modeling.metrics import Estimate

DATABASE = Path("mlflow.db")


def log_run(
    name: str,
    *,
    data: Dataset,
    source: str,
    role: str,
    metrics: Mapping[str, Estimate],
    parameters: Mapping[str, str | float],
    database: Path = DATABASE,
) -> str:
    """Record one model and return the ID of the run. `role` says what it may be used for."""
    mlflow = _mlflow(database)
    git_sha, uncommitted_changes = git_state()
    mlflow.set_experiment(f"glassbox-{source}")
    with mlflow.start_run(run_name=name) as run:
        mlflow.set_tags(
            {
                "role": role,
                "source": source,
                "git_sha": git_sha,
                "uncommitted_changes": str(uncommitted_changes),
                "data_sha256": data.data_sha256,
                **{f"split_{part}_sha256": sha for part, sha in data.splits_sha256.items()},
            }
        )
        mlflow.log_params(dict(parameters))
        for metric, estimate in metrics.items():
            mlflow.log_metric(metric, estimate.value)
            mlflow.log_metric(f"{metric}_low", estimate.low)
            mlflow.log_metric(f"{metric}_high", estimate.high)
        return str(run.info.run_id)


def run_tags(run_id: str, database: Path = DATABASE) -> dict[str, str]:
    """Return what was noted about a run, or raise an error if there is none."""
    # The ID becomes part of a path, so it must not contain anything else.
    if not re.fullmatch("[0-9a-f]{32}", run_id) or not database.exists():
        raise ValueError(f"{database}: no run with this ID")
    client = _mlflow(database).MlflowClient()
    try:
        return dict(client.get_run(run_id).data.tags)
    except Exception as error:
        raise ValueError(f"{database}: no run with this ID") from error


def _mlflow(database: Path) -> Any:
    # MLflow would otherwise report its use to its makers. It reads this when it is imported.
    os.environ["MLFLOW_DISABLE_TELEMETRY"] = "true"
    os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
    import mlflow  # Here because it takes seconds to load

    logging.getLogger("mlflow").setLevel(logging.WARNING)
    mlflow.set_tracking_uri(f"sqlite:///{database.as_posix()}")
    return mlflow
