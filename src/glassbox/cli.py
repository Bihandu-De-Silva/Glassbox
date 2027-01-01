"""The `glassbox` command."""

import json
import signal
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated
from uuid import UUID

import typer
from pydantic import ValidationError

from glassbox.audit import Anchor, Verification, verify
from glassbox.config import (
    load_data_settings,
    load_fairness_limits,
    load_feature_registry,
    load_model_settings,
    load_policy_assumptions,
    load_reason_texts,
    load_service_settings,
)
from glassbox.config.files import describe
from glassbox.data.synthetic import PLANTED, generate_customers, write_customers

if TYPE_CHECKING:
    from sqlalchemy import Engine

    from glassbox.config import ServiceSettings
    from glassbox.modeling.bundle import Gate

# Local variables stay out of error output, because they can hold applicant data.
app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
data = typer.Typer(no_args_is_help=True)
app.add_typer(data, name="data", help="Prepare the data that models are trained on.")
model = typer.Typer(no_args_is_help=True)
app.add_typer(model, name="model", help="Train models and write them as bundles.")

staff = typer.Typer(no_args_is_help=True)
app.add_typer(staff, name="staff", help="Manage the accounts of officers, auditors and admins.")
ops = typer.Typer(no_args_is_help=True)
app.add_typer(ops, name="ops", help="Stop automatic approval in an emergency, and allow it again.")
audit = typer.Typer(no_args_is_help=True)
app.add_typer(audit, name="audit", help="Check that nobody rewrote the audit log.")


@app.callback()
def main() -> None:
    """Consumer credit decisions that can be explained, challenged, audited and reproduced."""


@app.command()
def openapi(
    out: Annotated[
        Path, typer.Option(dir_okay=False, help="File to write. An existing one is replaced.")
    ] = Path("docs/openapi.json"),
) -> None:
    """Write the description of the HTTP API."""
    # Imported here because the training environment has the command but not FastAPI.
    from glassbox.api import create_app

    text = json.dumps(create_app().openapi(), indent=2) + "\n"
    try:
        out.write_text(text, encoding="utf-8", newline="\n")
    except OSError as error:
        typer.echo(f"{out}: cannot be written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Wrote {out}")


@app.command()
def demo(
    folder: Annotated[
        Path,
        typer.Option(file_okay=False, help="Folder of the demo's own key, model and database."),
    ] = Path("data/demo"),
) -> None:
    """Run the service and the page on synthetic data, until Ctrl+C."""
    # Imported here because it needs the packages of every environment.
    from glassbox.api.staff import DEMO_ACCOUNTS, DEMO_PASSWORD
    from glassbox.demo import prepare, running

    # A request to end the demo stops its processes in the same way as Ctrl+C.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        typer.echo("Preparing the demo. The first start trains a small model on SYNTHETIC data.")
        settings = prepare(folder)
        typer.echo("Starting the service and the page.")
        with running(settings) as demo:
            typer.echo(f"\n  Open in the browser:  {demo.page_url}")
            typer.echo(f"  API:                  {demo.api_url}/docs")
            typer.echo(f"  For staff:            {demo.page_url}/staff")
            typer.echo(f"  Staff accounts:       {', '.join(DEMO_ACCOUNTS)}")
            typer.echo(f"  Password for each:    {DEMO_PASSWORD}")
            typer.echo("\nAll data is synthetic. Press Ctrl+C to stop.")
            while True:
                demo.check()
                time.sleep(0.5)
    except KeyboardInterrupt:
        typer.echo("\nThe demo has stopped.")
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None


@data.command()
def synth(
    rows: Annotated[int, typer.Option(min=1, help="Number of customers.")] = 10_000,
    seed: Annotated[int, typer.Option(min=0, help="The same seed gives the same file.")] = 0,
    bias_strength: Annotated[
        float,
        typer.Option(
            min=0,
            max=1,
            help="Plant a disparity between two groups, to test the fairness gate. 0 plants none.",
        ),
    ] = 0,
    out: Annotated[
        Path | None,
        typer.Option(
            dir_okay=False,
            help="CSV file to write. An existing one is replaced. By default it goes into "
            "data/synthetic, or into data/planted_bias with a planted disparity.",
        ),
    ] = None,
) -> None:
    """Generate synthetic card customers: invented people, not fitted to real data."""
    if out is None:
        folder = PLANTED if bias_strength else "synthetic"
        out = Path("data") / folder / "credit_card_clients.csv"
    if bias_strength and PLANTED not in str(out):
        typer.echo(f"{out}: the path of a file with planted bias must contain {PLANTED}", err=True)
        raise typer.Exit(1)
    try:
        write_customers(generate_customers(rows, seed, bias_strength), out)
    except OSError as error:
        typer.echo(f"{out}: cannot be written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Wrote {rows} SYNTHETIC customers to {out}. They describe no real people.")
    if bias_strength:
        typer.echo("The file holds a PLANTED BIAS. Use it only to test the fairness gate.")


@data.command("prepare")
def prepare_data(
    source: Annotated[
        str, typer.Option(help="Which source of configs/data.yaml to read: real or synthetic.")
    ] = "real",
    configs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder with the configuration files.")
    ] = Path("configs"),
) -> None:
    """Check, clean and split a raw file. Prints counts only, never a row."""
    # Imported here because pandera takes a second to load and the other commands do not need it.
    import pandas as pd

    from glassbox.data.prepare import prepare
    from glassbox.features import build_features, check_features

    try:
        prepared = prepare(load_data_settings(configs / "data.yaml"), source)
        registry = load_feature_registry(configs / "features.yaml")
        allowed = pd.read_parquet(prepared.customers, columns=list(registry.allowed_columns))
        check_features(build_features(allowed, registry), registry, "features")
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    lineage = prepared.lineage
    typer.echo(f"Checked {lineage['rows']} rows of the {source} file, SHA-256 {lineage['sha256']}")
    for column, codes in lineage["undocumented_codes"].items():
        counts = ", ".join(f"{code}: {count} rows" for code, count in codes.items())
        typer.echo(f"  {column}, codes without an explanation: {counts}")
    typer.echo("Kept as they are, and counted:")
    for rule, count in prepared.cleaning.items():
        typer.echo(f"  {rule}: {count} rows")
    typer.echo("Splits:")
    for name, split in prepared.splits.items():
        share = split["defaults"] / split["rows"]
        typer.echo(f"  {name}: {split['rows']} rows, {share:.2%} defaults")
    typer.echo(f"All {len(registry.features)} features are within the ranges of the registry.")


RunsFolder = Annotated[
    Path, typer.Option(file_okay=False, help="Folder with the candidates, one per run.")
]


@model.command()
def baselines(
    source: Annotated[
        str, typer.Option(help="Which source of configs/data.yaml to use: real or synthetic.")
    ] = "real",
    configs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder with the configuration files.")
    ] = Path("configs"),
) -> None:
    """Measure a constant prediction and a logistic regression, and log both to MLflow."""
    # Imported here because the service environment has the command but not scikit-learn.
    from glassbox.modeling.baselines import CONSTANT, predict_baselines
    from glassbox.modeling.dataset import load_dataset
    from glassbox.modeling.metrics import Economics, measure
    from glassbox.modeling.tracking import log_run

    try:
        settings = load_model_settings(configs / "model.yaml")
        policy = load_policy_assumptions(configs / "policy.yaml")
        registry = load_feature_registry(configs / "features.yaml")
        customers = load_dataset(
            load_data_settings(configs / "data.yaml").source(source).folder, registry
        )
        economics = Economics(policy.break_even, policy.margin, policy.loss_given_default)
        predictions, coefficients = predict_baselines(customers, "policy")
        target = customers.rows("policy")[1]
        typer.echo(f"Measured on {len(target)} rows, {target.mean():.2%} of them defaults:")
        for name, probability in predictions.items():
            metrics = measure(target, probability, economics, seed=settings.seed)
            parameters = {} if name == CONSTANT else coefficients
            log_run(
                name,
                data=customers,
                source=source,
                role="baseline",
                metrics=metrics,
                parameters={"seed": settings.seed, **parameters},
            )
            typer.echo(f"\n{name}")
            for metric, estimate in metrics.items():
                typer.echo(f"  {metric}: {estimate}")
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None


@model.command()
def train(
    source: Annotated[
        str, typer.Option(help="Which source of configs/data.yaml to use: real or synthetic.")
    ] = "real",
    configs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder with the configuration files.")
    ] = Path("configs"),
    runs: RunsFolder = Path("runs"),
) -> None:
    """Tune, train, calibrate and measure a model, log it to MLflow and keep it in `runs/`."""
    # Imported here because the service environment has the command but not scikit-learn.
    from glassbox.modeling.tracking import log_run
    from glassbox.pipeline import CANDIDATE, read_configuration, train_candidate, write_candidate

    try:
        folder = load_data_settings(configs / "data.yaml").source(source).folder
        candidate = train_candidate(source, folder, read_configuration(configs))
        run_id = log_run(
            CANDIDATE,
            data=candidate.data,
            source=source,
            role="candidate",
            metrics=candidate.ladder[CANDIDATE],
            parameters={"seed": candidate.configuration.model.seed}
            | dict(candidate.result.tuned.parameters),
        )
        bundle = write_candidate(candidate, runs / run_id)
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    for name, metrics in candidate.ladder.items():
        typer.echo(f"\n{name}")
        for metric, estimate in metrics.items():
            typer.echo(f"  {metric}: {estimate}")
    typer.echo("\nlightgbm minus logistic_regression, on the same rows")
    for metric, estimate in candidate.gain.items():
        typer.echo(f"  {metric}: {estimate}")
    typer.echo(f"\nWrote {bundle}")
    typer.echo(f"To check it and let it run: glassbox model promote {run_id}")


@model.command()
def promote(
    run_id: Annotated[str, typer.Argument(help="The ID that `glassbox model train` printed.")],
    rationale: Annotated[
        str | None, typer.Option(help="Why this model may run. Asked for when left out.")
    ] = None,
    acknowledge: Annotated[
        str | None,
        typer.Option(help="What to say about the warnings, if there are any. Asked for as well."),
    ] = None,
    active: Annotated[
        str | None,
        typer.Option(help="Name of the bundle in use, needed when --out holds several."),
    ] = None,
    configs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder with the configuration files.")
    ] = Path("configs"),
    runs: RunsFolder = Path("runs"),
    out: Annotated[
        Path, typer.Option(file_okay=False, help="Folder that receives the finished bundle.")
    ] = Path("bundles"),
) -> None:
    """Check every gate, ask for a reason and write the bundle that the service may use.

    This opens the vault with gender and age, to measure how the model treats groups.
    """
    from glassbox.fairness.audit import judge_model
    from glassbox.modeling.dataset import load_dataset
    from glassbox.modeling.tracking import run_tags
    from glassbox.pipeline import MEASURED_ON
    from glassbox.promotion import describe_gates, find_active, promote

    def ask(gates: "Sequence[Gate]") -> str:
        typer.echo(describe_gates(gates))
        return typer.prompt("Why may this model run?") if rationale is None else rationale

    def answer(warnings: Sequence[str]) -> str:
        typer.echo("The fairness gate has warnings. These gaps may be larger than allowed:")
        for warning in warnings:
            typer.echo(f"  {warning}")
        return typer.prompt("What do you say to them?") if acknowledge is None else acknowledge

    try:
        tags = run_tags(run_id)
        if tags["role"] != "candidate":
            raise ValueError(f"{run_id}: a {tags['role']} is never promoted, only a candidate")
        registry = load_feature_registry(configs / "features.yaml")
        source = load_data_settings(configs / "data.yaml").source(tags["source"])
        settings = load_model_settings(configs / "model.yaml")
        limits = load_fairness_limits(configs / "fairness.yaml")
        in_use = find_active(out, active, tags["source"])
        texts = load_reason_texts(configs.parent / "locales" / "reason_codes.yaml")
        typer.echo("Checking every gate. The explanations of 500 cases take about a minute.")
        dataset = load_dataset(source.folder, registry)
        bundle = promote(
            runs / run_id,
            dataset,
            out,
            settings.gates,
            ask,
            audit=lambda finished: judge_model(
                finished,
                dataset,
                source.folder / "vault",
                limits,
                in_use,
                source=tags["source"],
                part=MEASURED_ON,
                seed=settings.seed,
            ),
            acknowledge=answer,
            texts=texts,
        )
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Wrote {bundle}")


@model.command()
def benchmark(
    bundle: Annotated[Path, typer.Argument(file_okay=False, help="Folder of the bundle.")],
    source: Annotated[
        str, typer.Option(help="Which source of configs/data.yaml to use: real or synthetic.")
    ] = "real",
    configs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder with the configuration files.")
    ] = Path("configs"),
    docs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder that receives the published results.")
    ] = Path("docs"),
) -> None:
    """Measure the price of restraint. This opens the vault with gender and age."""
    from glassbox.modeling.bundle import load_bundle
    from glassbox.modeling.metrics import Estimate
    from glassbox.pipeline import price_restraint, read_configuration
    from glassbox.report import PRICE_FILE, write_results

    try:
        folder = load_data_settings(configs / "data.yaml").source(source).folder
        prices = price_restraint(source, folder, load_bundle(bundle), read_configuration(configs))
        file = write_results(prices, docs / PRICE_FILE)
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    for name, result in prices["benchmarks"].items():
        typer.echo(f"\n{name} minus the candidate, on the same rows")
        for metric, found in result["minus_candidate"].items():
            typer.echo(f"  {metric}: {Estimate(**found)}")
    typer.echo(f"\nWrote {file}")


@model.command()
def mitigate(
    bundle: Annotated[
        Path, typer.Argument(file_okay=False, help="Folder of the bundle, promoted or not.")
    ],
    source: Annotated[
        str, typer.Option(help="Which source of configs/data.yaml to use: real or synthetic.")
    ] = "real",
    configs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder with the configuration files.")
    ] = Path("configs"),
    docs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder that receives the published results.")
    ] = Path("docs"),
) -> None:
    """Compare ways to reduce unfairness. This opens the vault with gender and age."""
    from glassbox.pipeline import compare_mitigations, read_configuration
    from glassbox.report import write_mitigations

    try:
        folder = load_data_settings(configs / "data.yaml").source(source).folder
        limits = load_fairness_limits(configs / "fairness.yaml")
        study = compare_mitigations(source, folder, bundle, read_configuration(configs), limits)
        files = write_mitigations(study, docs)
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    for file in files:
        typer.echo(f"Wrote {file}")


@model.command("compare-dice")
def compare_dice(
    bundle: Annotated[Path, typer.Argument(file_okay=False, help="Folder of the bundle.")],
    source: Annotated[
        str, typer.Option(help="Which source of configs/data.yaml to use: real or synthetic.")
    ] = "real",
    cases: Annotated[int, typer.Option(min=1, help="How many customers to ask about.")] = 60,
    configs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder with the configuration files.")
    ] = Path("configs"),
    docs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder that receives the published results.")
    ] = Path("docs"),
) -> None:
    """Compare the search for alternatives with the library DiCE. Takes a few minutes."""
    from glassbox.pipeline import compare_with_dice
    from glassbox.report import DICE_FILE, write_results

    try:
        folder = load_data_settings(configs / "data.yaml").source(source).folder
        results = compare_with_dice(source, folder, bundle, cases)
        file = write_results(results, docs / DICE_FILE)
    except OSError as error:
        typer.echo(f"{error.filename}: cannot be read or written ({error.strerror})", err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    typer.echo(json.dumps(results, indent=2))
    typer.echo(f"Wrote {file}")


@model.command()
def report(
    bundle: Annotated[
        Path,
        typer.Argument(
            file_okay=False, help="A promoted bundle, or the run of a refused model: runs/<run id>."
        ),
    ],
    docs: Annotated[
        Path, typer.Option(file_okay=False, help="Folder that receives the published results.")
    ] = Path("docs"),
) -> None:
    """Write the published results of a model that `glassbox model promote` has judged."""
    from glassbox.report import write_report

    try:
        files = write_report(bundle, docs)
    except (OSError, ValueError, KeyError) as error:
        typer.echo(f"{bundle}: no complete results ({error})", err=True)
        raise typer.Exit(1) from None
    for file in files:
        typer.echo(f"Wrote {file}")


ServiceConfigs = Annotated[
    Path, typer.Option("--configs", file_okay=False, help="Folder with the configuration files.")
]


def _parse_anchor(text: str) -> Anchor:
    try:
        return Anchor.parse(text)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from None


@audit.command("verify")
def verify_chain(
    anchor: Annotated[
        Anchor | None,
        typer.Option(
            parser=_parse_anchor,
            metavar="SEQUENCE:HASH",
            help="An anchor printed earlier. Only this reveals a removed end or a rebuilt chain.",
        ),
    ] = None,
    configs: ServiceConfigs = Path("configs"),
) -> None:
    """Check the whole audit chain, and name the first broken entry."""
    last = _verified(configs, anchor).last
    typer.echo(f"The audit chain is intact: {last.sequence if last else 0} entries.")


@audit.command("anchor")
def print_anchor(configs: ServiceConfigs = Path("configs")) -> None:
    """Check the chain and print its latest number and hash, to be stored somewhere else."""
    last = _verified(configs).last
    if last is None:
        typer.echo("The audit log is empty, so there is nothing to anchor.", err=True)
        raise typer.Exit(1)
    typer.echo(str(last))


@app.command("replay")
def replay_decision(
    decision_id: Annotated[UUID, typer.Argument(help="The id, as the audit page shows it.")],
    configs: ServiceConfigs = Path("configs"),
) -> None:
    """Compute a stored decision again with the model of then, and show what differs."""
    from glassbox.api.replay import replay

    with _database(configs) as (engine, settings):
        result = replay(
            engine, settings.audit_key, settings.bundle_dir, decision_id, by=COMMAND_LINE
        )
    if result is None:
        typer.echo("There is no decision with this id.", err=True)
        raise typer.Exit(1)
    typer.echo(f"{result.outcome}: decided with {result.bundle_id}")
    if result.obstacle:
        typer.echo(f"It cannot be replayed: {_OBSTACLES[result.obstacle]}", err=True)
        raise typer.Exit(2)
    for difference in result.differences:
        text = f"  {difference.aspect}: not what the audit log recorded"
        if difference.recorded is not None:
            text = f"  {difference.aspect}: recorded {difference.recorded or 'nothing'}"
            text += f", computed {difference.computed or 'nothing'}"
        typer.echo(text, err=True)
    if result.differences:
        raise typer.Exit(1)


_OBSTACLES = {
    "erased": "the application has been erased.",
    "bundle_missing": "its bundle is not in the folder of the bundles.",
    "bundle_changed": "its bundle was changed or cannot be read.",
}


def _verified(configs: Path, anchor: Anchor | None = None) -> Verification:
    """Check the chain in the database of the service, and stop the command if it is broken."""
    from sqlalchemy.orm import Session

    from glassbox.store import SqlAuditLog

    with _database(configs) as (engine, settings), Session(engine) as session:
        result = verify(SqlAuditLog(session), settings.audit_key, anchor)
    if result.broken:
        typer.echo(
            f"The audit chain is broken at entry {result.broken.sequence}: {result.broken.reason}.",
            err=True,
        )
        raise typer.Exit(1)
    return result


@contextmanager
def _database(
    configs: Path, subject: str = "account"
) -> "Iterator[tuple[Engine, ServiceSettings]]":
    """Open the database of the service, and end the command with a message if that fails."""
    # Imported here because the training environment has the command but not SQLAlchemy.
    from sqlalchemy.exc import DatabaseError

    from glassbox.store import create_database_engine

    try:
        settings = load_service_settings(configs / "service.yaml")
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    engine = create_database_engine(settings.database_url.get_secret_value())
    try:
        # SQLite would create a missing file, and an empty log would then pass.
        if engine.url.database and not Path(engine.url.database).is_file():
            raise FileNotFoundError
        yield engine, settings
    except (FileNotFoundError, DatabaseError):
        message = "The database is missing or cannot be read. `alembic upgrade head` creates it."
        typer.echo(message, err=True)
        raise typer.Exit(1) from None
    except ValidationError as error:  # Its own text would repeat the password.
        typer.echo(describe(error, subject), err=True)
        raise typer.Exit(1) from None
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    finally:
        engine.dispose()


COMMAND_LINE = "command line"  # Who acts, in the audit log. There is no sign-in here.
StaffName = Annotated[str, typer.Argument(help="Such as jonas.weber")]
StaffPassword = Annotated[
    str,
    typer.Option(
        prompt=True,
        confirmation_prompt=True,
        hide_input=True,
        help="At least 12 characters. Leave it out to type it unseen.",
    ),
]


@staff.command("create")
def create_staff(
    name: StaffName,
    role: Annotated[str, typer.Option(help="officer, auditor or admin")],
    password: StaffPassword,
    configs: ServiceConfigs = Path("configs"),
) -> None:
    """Create a staff account."""
    from glassbox.api.staff import NewStaff, create_account

    with _database(configs) as (engine, settings):
        new = NewStaff.model_validate({"username": name, "role": role, "password": password})
        create_account(
            engine, settings.audit_key, new.username, new.role, new.password, by=COMMAND_LINE
        )
    typer.echo(f"Created {name} as {role}.")


@staff.command("disable")
def disable_staff(name: StaffName, configs: ServiceConfigs = Path("configs")) -> None:
    """Lock an account at once, also for somebody who is signed in."""
    from glassbox.api.staff import disable_account

    with _database(configs) as (engine, settings):
        disable_account(engine, settings.audit_key, name, by=COMMAND_LINE)
    typer.echo(f"Disabled {name}.")


@staff.command("reset")
def reset_staff(
    name: StaffName, password: StaffPassword, configs: ServiceConfigs = Path("configs")
) -> None:
    """Set a new password. This also unlocks a disabled account."""
    from glassbox.api.staff import NewPassword, reset_password

    with _database(configs) as (engine, settings):
        new = NewPassword.model_validate({"password": password})
        reset_password(engine, settings.audit_key, name, new.password, by=COMMAND_LINE)
    typer.echo(f"{name} has a new password.")


@staff.command("demo")
def create_demo_staff(configs: ServiceConfigs = Path("configs")) -> None:
    """Create the accounts of the demo. Their password is public, so this needs demo mode."""
    from glassbox.api.staff import DEMO_ACCOUNTS, DEMO_PASSWORD, create_demo_accounts

    with _database(configs) as (engine, settings):
        create_demo_accounts(engine, settings.audit_key, settings.env)
    typer.echo(f"{', '.join(DEMO_ACCOUNTS)} can sign in with the password {DEMO_PASSWORD}.")


Reason = Annotated[
    str, typer.Option(help="Why, in at least 10 characters. Staff and auditors can read it.")
]


@ops.command("pause-auto")
def pause_auto(reason: Reason, configs: ServiceConfigs = Path("configs")) -> None:
    """Send every new application to a person, from now on and without a restart."""
    from glassbox.api.operations import set_auto_approval

    with _database(configs, "reason") as (engine, settings):
        set_auto_approval(engine, settings.audit_key, paused=True, reason=reason, by=COMMAND_LINE)
    typer.echo("Automatic approval is stopped. Every new application goes to a person.")
    typer.echo("Earlier decisions stay as they are. To allow it again: glassbox ops resume-auto")


@ops.command("resume-auto")
def resume_auto(reason: Reason, configs: ServiceConfigs = Path("configs")) -> None:
    """Allow the automatic approval of new applications with a low risk again."""
    from glassbox.api.operations import set_auto_approval

    with _database(configs, "reason") as (engine, settings):
        set_auto_approval(engine, settings.audit_key, paused=False, reason=reason, by=COMMAND_LINE)
    typer.echo("New applications with a low risk can be approved automatically again.")
    typer.echo("Cases that are waiting still need a person.")
