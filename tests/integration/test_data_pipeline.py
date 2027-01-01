"""The whole way from a raw file to a model and the exploration notebook, on synthetic data."""

import ast
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
from api_helpers import ROOT
from typer.testing import CliRunner

from glassbox.cli import app

NOTEBOOK = ROOT / "notebooks/explore_data.ipynb"


@pytest.fixture
def workplace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder with the configuration and prepared synthetic data."""
    shutil.copytree(ROOT / "configs", tmp_path / "configs")
    monkeypatch.chdir(tmp_path)
    for arguments in (["synth", "--rows", "6000"], ["prepare", "--source", "synthetic"]):
        result = CliRunner().invoke(app, ["data", *arguments])
        assert result.exit_code == 0, result.output
    assert "All 15 features are within the ranges" in result.output
    return tmp_path


def test_preparation_writes_every_part_into_the_folder_of_its_source(workplace: Path) -> None:
    folder = workplace / "data/synthetic"
    written = {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}

    splits = {f"splits/{name}.txt" for name in ("train", "valid", "calib", "policy", "test")}
    assert written == {
        "credit_card_clients.csv",
        "interim/cleaning.json",
        "interim/customers.parquet",
        "interim/lineage.json",
        "vault/protected.parquet",
        "splits/manifest.json",
        *splits,
    }


def test_a_feature_outside_its_range_stops_the_command(workplace: Path) -> None:
    registry = workplace / "configs/features.yaml"
    text = registry.read_text(encoding="utf-8")
    registry.write_text(text.replace("[0, 50]", "[0, 0.01]"), encoding="utf-8")

    result = CliRunner().invoke(app, ["data", "prepare", "--source", "synthetic"])

    assert result.exit_code == 1
    assert "features: payment_to_limit: must be from 0 to 0.01" in result.output


def test_notebook_is_stored_without_outputs() -> None:
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]

    for cell in cells:
        assert not cell.get("outputs"), "clear the outputs before you commit"
        assert cell.get("execution_count") is None


def test_notebook_runs_and_shows_no_small_group(workplace: Path) -> None:
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    names: dict[str, object] = {}
    shown = []
    for cell in cells:
        if cell["cell_type"] != "code":
            continue
        code = "".join(cell["source"]).replace('SOURCE = "real"', 'SOURCE = "synthetic"')
        tree = ast.parse(code)
        last = tree.body.pop()
        if isinstance(last, ast.Expr):  # Jupyter shows the value of such a line.
            exec(compile(tree, "cell", "exec"), names)  # noqa: S102
            shown.append(eval(compile(ast.Expression(last.value), "cell", "eval"), names))  # noqa: S307
        else:
            exec(code, names)  # noqa: S102

    tables = [table for table in shown if isinstance(table, pd.DataFrame)]
    grouped = [table for table in tables if "default_rate" in table]
    assert len(shown) == 6
    assert len(grouped) == 3
    for table in grouped:
        assert len(table) > 1
        assert (table["rows"] >= 200).all()
        assert (table["defaults"] >= 50).all()
