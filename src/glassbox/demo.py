"""Run the whole system on this machine with synthetic data: `glassbox demo`.

The demo has a key, a model and a database of its own. It passes them to the service and the page
as variables, which win over a `.env` file, so it never touches the ones used for development.
"""

import os
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx2
from alembic import command
from alembic.config import Config
from pydantic import SecretStr

from glassbox.api.staff import create_demo_accounts
from glassbox.config import Environment, load_data_settings, load_fairness_limits, load_reason_texts
from glassbox.config.data import DataSettings, DataSource, Split
from glassbox.data.prepare import prepare as prepare_data
from glassbox.data.synthetic import generate_customers, write_customers
from glassbox.fairness.audit import judge_model
from glassbox.pipeline import MEASURED_ON, read_configuration, train_candidate, write_candidate
from glassbox.promotion import promote
from glassbox.store import create_database_engine

# Everything is started from the root of the repository, like the other commands.
CONFIGS = Path("configs")
LOCALES = Path("locales")
PAGE = Path("src/glassbox/ui/app.py")
HOST = "127.0.0.1"
ROWS = 60_000
# A model learns enough from few customers. Comparing groups needs many, and these cost nothing.
SHARES: dict[Split, float] = {
    "train": 0.1,
    "valid": 0.05,
    "calib": 0.25,
    "policy": 0.55,
    "test": 0.05,
}
EXPLAINED = 30  # Explanations to check. A real promotion checks 500, which takes a minute.
REASON = "Written by the demo. The model saw invented customers only."
SECONDS_TO_START = 120  # The first start on a slow disk compiles hundreds of modules.
SECONDS_TO_STOP = 10


class DemoError(ValueError):
    """The demo cannot start or go on. The message says what to do."""


@dataclass(frozen=True)
class Demo:
    """A running demo."""

    page_url: str
    api_url: str
    processes: dict[str, subprocess.Popen[bytes]]

    def check(self) -> None:
        """Raise an error if one of the processes has ended."""
        for name, process in self.processes.items():
            if process.poll() is not None:
                raise DemoError(f"The {name} stopped by itself. The lines above say why.")


def prepare(folder: Path) -> dict[str, str]:
    """Create what is missing in the folder, and return the settings of the demo."""
    folder.mkdir(parents=True, exist_ok=True)
    bundles = folder / "bundles"
    if not bundles.is_dir():
        _train(folder, bundles)
    names = sorted(path.name for path in bundles.iterdir() if path.is_dir())
    if len(names) != 1:
        raise DemoError(f"{bundles}: expected one bundle. Delete this folder to train a new one.")

    database = folder / "glassbox.sqlite3"
    key = _key(folder / "audit.key", database)
    database_url = f"sqlite:///{database.as_posix()}"
    migrations = Config(toml_file="pyproject.toml")
    migrations.attributes["database_url"] = database_url
    command.upgrade(migrations, "head")
    engine = create_database_engine(database_url)
    try:
        create_demo_accounts(engine, SecretStr(key), Environment.DEMO)
    finally:
        engine.dispose()
    return {
        "GLASSBOX_ENV": "demo",
        "GLASSBOX_AUDIT_KEY": key,
        "GLASSBOX_BUNDLE_DIR": str(bundles),
        "GLASSBOX_BUNDLE_ID": names[0],
        "GLASSBOX_DATABASE_URL": database_url,
    }


@contextmanager
def running(settings: dict[str, str]) -> Iterator[Demo]:
    """Start the service and the page, wait until both answer, and stop them at the end."""
    api_port, page_port = _free_port(8000), _free_port(8501)
    api_url, page_url = f"http://{HOST}:{api_port}", f"http://{HOST}:{page_port}"
    environment = {**os.environ, **settings, "GLASSBOX_API_URL": api_url}
    demo = Demo(page_url, api_url, {})
    interrupted = False
    try:
        service = ["uvicorn", "--factory", "glassbox.api:create_app", "--log-level", "warning"]
        service += ["--host", HOST, "--port", str(api_port)]
        demo.processes["service"] = _start(service, environment)
        page = ["streamlit", "run", str(PAGE), "--logger.hideWelcomeMessage", "true"]
        page += ["--server.headless", "true"]  # Without opening a browser by itself
        page += ["--server.address", HOST, "--server.port", str(page_port)]
        demo.processes["page"] = _start(page, environment)
        _wait_until_ready(demo, [f"{api_url}/readyz", f"{page_url}/_stcore/health"])
        yield demo
    except KeyboardInterrupt:
        interrupted = True
        raise
    finally:
        _stop(list(demo.processes.values()), interrupted)


def _train(folder: Path, bundles: Path) -> None:
    file = folder / "credit_card_clients.csv"
    write_customers(generate_customers(ROWS, seed=0), file)
    # The same steps as with real data, in the folder of the demo
    source = DataSource(file=file, folder=folder, how_to_get="The demo creates it")
    splits = load_data_settings(CONFIGS / "data.yaml").splits.model_copy(update={"shares": SHARES})
    prepare_data(DataSettings(sources={"demo": source}, splits=splits), "demo")
    candidate = train_candidate("synthetic", folder, read_configuration(CONFIGS))
    # Moved into place only when it is complete, so an interrupted first start can be repeated.
    with TemporaryDirectory(dir=folder, ignore_cleanup_errors=True) as unfinished:
        run, out = Path(unfinished) / "run", Path(unfinished) / "bundles"
        write_candidate(candidate, run)
        texts = load_reason_texts(LOCALES / "reason_codes.yaml")
        limits = load_fairness_limits(CONFIGS / "fairness.yaml")
        model = candidate.configuration.model
        promote(
            run,
            candidate.data,
            out,
            model.gates,
            lambda _: REASON,
            audit=lambda bundle: judge_model(
                bundle,
                candidate.data,
                folder / "vault",
                limits,
                source="synthetic",
                part=MEASURED_ON,
                seed=model.seed,
            ),
            acknowledge=lambda _: REASON,
            texts=texts,
            cases=EXPLAINED,
        )
        out.rename(bundles)


def _key(file: Path, database: Path) -> str:
    """Return the key of the demo, and create it at the first start."""
    if not file.exists():
        if database.exists():
            # A new key would make every entry in the audit log look forged.
            raise DemoError(f"{file}: missing, but {database} needs it. Delete {file.parent}.")
        # Readable by its owner only. Windows ignores the mode and uses the rights of the folder.
        with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as new:
            new.write(secrets.token_hex(32))
    return file.read_text().strip()


def _free_port(preferred: int) -> int:
    """Return the usual port, or any free one if another program has it."""
    try:
        with socket.create_server((HOST, preferred)):
            return preferred
    except OSError:
        with socket.create_server((HOST, 0)) as server:
            return int(server.getsockname()[1])


def _start(module: list[str], environment: dict[str, str]) -> subprocess.Popen[bytes]:
    program = sys.executable
    real = getattr(sys, "_base_executable", program)
    if sys.platform == "win32" and program != real:
        # There, python.exe of a virtual environment only launches the real one, which would live on
        # for a moment after the launcher has ended. multiprocessing avoids it in the same way.
        environment = {**environment, "__PYVENV_LAUNCHER__": program}
        program = real
    return subprocess.Popen([program, "-m", *module], env=environment)  # noqa: S603


def _wait_until_ready(demo: Demo, urls: list[str]) -> None:
    deadline = time.monotonic() + SECONDS_TO_START
    # Without the proxy of the environment, which often cannot reach this machine
    with httpx2.Client(trust_env=False, timeout=5) as http:
        while urls:
            demo.check()
            if time.monotonic() > deadline:
                raise DemoError(f"{urls[0]} did not answer within {SECONDS_TO_START} seconds.")
            try:
                if http.get(urls[0]).is_success:
                    urls = urls[1:]
                    continue
            except httpx2.TransportError:
                pass
            time.sleep(0.2)


def _stop(processes: list[subprocess.Popen[bytes]], interrupted: bool) -> None:
    """End every process, and return when all are gone."""
    # Ctrl+C reaches every process in the terminal. Windows has no polite signal besides that, and
    # terminating there would cut the shutdown short.
    if not (interrupted and os.name == "nt"):
        for process in processes:
            process.terminate()
    try:
        deadline = time.monotonic() + SECONDS_TO_STOP
        for process in processes:
            process.wait(max(0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        pass
    finally:  # Also after a second Ctrl+C
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()
