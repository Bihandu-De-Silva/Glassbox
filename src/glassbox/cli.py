"""The `glassbox` command."""

from pathlib import Path
from typing import Annotated

import typer

from glassbox.data.synthetic import generate_applications, write_applications

# Local variables stay out of error output, because they can hold applicant data.
app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
data = typer.Typer(no_args_is_help=True)
app.add_typer(data, name="data", help="Prepare the data that models are trained on.")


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
