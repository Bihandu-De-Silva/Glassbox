"""The `glassbox` command."""

from pathlib import Path
from typing import Annotated

import typer

from glassbox.config import load_model_settings
from glassbox.data.synthetic import generate_applications, write_applications

# Local variables stay out of error output, because they can hold applicant data.
app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
data = typer.Typer(no_args_is_help=True)
app.add_typer(data, name="data", help="Prepare the data that models are trained on.")
model = typer.Typer(no_args_is_help=True)
app.add_typer(model, name="model", help="Train models and write them as bundles.")


@app.callback()
def main() -> None:
    """Consumer credit decisions that can be explained, challenged, audited and reproduced."""


@data.command()
def synth(
    rows: Annotated[int, typer.Option(min=1, help="Number of applications.")] = 10_000,
    seed: Annotated[int, typer.Option(min=0, help="The same seed gives the same file.")] = 0,
    out: Annotated[
        Path, typer.Option(dir_okay=False, help="CSV file to write. An existing one is replaced.")
    ] = Path("data/synthetic/application_train.csv"),
) -> None:
    """Generate synthetic applications: invented people, not fitted to real data."""
    try:
        write_applications(generate_applications(rows, seed), out)
    except OSError as error:
        typer.echo(f"{out}: cannot be written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Wrote {rows} SYNTHETIC applications to {out}. They describe no real people.")


@model.command()
def train(
    data: Annotated[
        Path, typer.Option(dir_okay=False, help="CSV file with applications and their TARGET.")
    ] = Path("data/synthetic/application_train.csv"),
    configs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder with the configuration files.")
    ] = Path("configs"),
    out: Annotated[
        Path, typer.Option(file_okay=False, help="Folder that receives the new bundle folder.")
    ] = Path("bundles"),
) -> None:
    """Train and calibrate a model, and write it as a bundle."""
    # Imported here because the service environment has the command but not scikit-learn.
    from glassbox.modeling.train import train_bundle

    try:
        bundle, metrics = train_bundle(
            data=data,
            settings=load_model_settings(configs / "model.yaml"),
            registry_file=configs / "features.yaml",
            policy_file=configs / "policy.yaml",
            out=out,
        )
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Wrote {bundle}")
    for name, value in metrics.items():
        typer.echo(f"  {name}: {value:.4g}")
