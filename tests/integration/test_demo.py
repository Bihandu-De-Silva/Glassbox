"""The demo with its real processes: from an application to its entry in the audit log."""

import os
import shutil
import signal
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx2
import pytest
from api_helpers import HIGH_RISK, LOW_RISK, ROOT
from pydantic import SecretStr
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from glassbox import demo
from glassbox.audit import Verification, verify
from glassbox.cli import app
from glassbox.store import SqlAuditLog, create_database_engine

DATABASE = "glassbox.sqlite3"


@pytest.fixture(scope="module")
def prepared(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder after the first preparation, so that the model is trained once."""
    folder = tmp_path_factory.mktemp("prepared") / "demo"
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.chdir(ROOT)
        demo.prepare(folder)
    return folder


@pytest.fixture
def folder(prepared: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(ROOT)
    return Path(shutil.copytree(prepared, tmp_path / "demo"))


def apply(http: httpx2.Client, application: dict[str, object]) -> dict[str, str]:
    key = {"Idempotency-Key": str(uuid4())}
    answer = http.post("/v1/applications", json=application, headers=key)
    assert answer.status_code == 201
    receipt: dict[str, str] = answer.json()
    return receipt


def status(http: httpx2.Client, receipt: dict[str, str]) -> str:
    credentials = {name: receipt[name] for name in ("reference", "access_code")}
    token = http.post("/v1/auth/applicant", json=credentials).json()["token"]
    path = f"/v1/applications/{receipt['reference']}"
    answer = http.get(path, headers={"Authorization": f"Bearer {token}"})
    return str(answer.json()["status"])


def check_audit_log(settings: dict[str, str]) -> Verification:
    engine = create_database_engine(settings["GLASSBOX_DATABASE_URL"])
    with Session(engine) as session:
        result = verify(SqlAuditLog(session), SecretStr(settings["GLASSBOX_AUDIT_KEY"]))
    engine.dispose()
    return result


def is_open(url: str) -> bool:
    address = urlsplit(url)
    with socket.socket() as connection:
        connection.settimeout(2)
        return connection.connect_ex((address.hostname, address.port)) == 0


def test_an_application_reaches_the_audit_log_and_a_second_run_goes_on(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # What a developer has set for other work must not reach the demo.
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", "a-key-that-the-demo-must-never-use")
    monkeypatch.setenv("GLASSBOX_BUNDLE_ID", "another-bundle")
    monkeypatch.setenv("GLASSBOX_DATABASE_URL", f"sqlite:///{(tmp_path / 'mine').as_posix()}")
    settings = demo.prepare(folder)

    with (
        demo.running(settings) as first,
        httpx2.Client(base_url=first.api_url, trust_env=False) as http,
    ):
        assert httpx2.get(first.page_url, trust_env=False).is_success
        low, high = apply(http, LOW_RISK), apply(http, HIGH_RISK)
        assert (status(http, low), status(http, high)) == ("approved", "in_review")
    assert not is_open(first.page_url)
    assert not is_open(first.api_url)

    before = check_audit_log(settings)
    assert before.broken is None
    assert before.last

    assert demo.prepare(folder) == settings
    with (
        demo.running(settings) as second,
        httpx2.Client(base_url=second.api_url, trust_env=False) as http,
    ):
        assert status(http, low) == "approved"
        apply(http, LOW_RISK)

    after = check_audit_log(settings)
    assert after.broken is None
    assert after.last
    assert after.last.sequence > before.last.sequence
    assert not (tmp_path / "mine").exists()


def test_one_changed_byte_of_the_bundle_stops_the_demo(folder: Path) -> None:
    (model,) = folder.glob("bundles/*/model.txt")
    content = bytearray(model.read_bytes())
    content[len(content) // 2] ^= 1
    model.write_bytes(content)

    result = CliRunner().invoke(app, ["demo", "--folder", str(folder)])

    assert result.exit_code == 1
    assert "The service stopped by itself" in result.output
    assert "Open in the browser" not in result.output


@pytest.mark.parametrize("to_all", [True, False], ids=["Ctrl+C", "SIGTERM"])
def test_the_command_ends_with_all_its_processes(folder: Path, to_all: bool) -> None:
    if sys.platform == "win32":  # Not a mark, so that mypy skips the rest there too
        pytest.skip("Windows cannot send Ctrl+C to one program")
    command = [sys.executable, "-c", "from glassbox.cli import app; app()"]
    process = subprocess.Popen(
        [*command, "demo", "--folder", str(folder)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,  # A group of its own, as in a terminal
    )
    assert process.stdout
    lines: list[str] = []
    for line in process.stdout:
        lines.append(line)
        if "Press Ctrl+C" in line:
            break
    urls = [word.removesuffix("/docs") for word in "".join(lines).split() if "http://" in word]
    assert len(urls) == 3  # For applicants, the API and the staff
    assert all(is_open(url) for url in urls)

    if to_all:
        os.killpg(process.pid, signal.SIGINT)
    else:
        process.terminate()
    rest, _ = process.communicate(timeout=30)

    assert process.returncode == 0
    assert "The demo has stopped." in rest
    assert "Traceback" not in rest
    assert not any(is_open(url) for url in urls)
    assert (folder / "audit.key").read_text() not in "".join(lines) + rest


def test_an_interrupted_first_start_can_be_repeated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(run: Path, data: object, out: Path, *_: object, **__: object) -> None:
        (out / "half").mkdir(parents=True)
        raise KeyboardInterrupt

    monkeypatch.chdir(ROOT)
    with monkeypatch.context() as patch:
        patch.setattr(demo, "promote", interrupt)
        with pytest.raises(KeyboardInterrupt):
            demo.prepare(tmp_path)
    prepared = {"credit_card_clients.csv", "interim", "splits", "vault"}
    assert {path.name for path in tmp_path.iterdir()} == prepared

    assert demo.prepare(tmp_path)["GLASSBOX_BUNDLE_ID"]


def test_a_lost_key_is_not_replaced(folder: Path) -> None:
    (folder / "audit.key").unlink()

    result = CliRunner().invoke(app, ["demo", "--folder", str(folder)])

    assert result.exit_code == 1
    assert "audit.key: missing" in result.output
    assert not (folder / "audit.key").exists()


def test_every_demo_has_its_own_key(prepared: Path, tmp_path: Path) -> None:
    key = demo._key(tmp_path / "audit.key", tmp_path / DATABASE)

    assert len(key) == 64
    assert key != (prepared / "audit.key").read_text()
    if sys.platform != "win32":
        assert (tmp_path / "audit.key").stat().st_mode & 0o077 == 0


def test_a_port_in_use_is_replaced() -> None:
    with socket.create_server((demo.HOST, 0)) as other:
        taken = other.getsockname()[1]
        free = demo._free_port(taken)
    assert free != taken
    assert demo._free_port(free) == free


def test_nothing_in_the_folder_of_the_demo_reaches_git() -> None:
    files = [f"data/demo/{name}" for name in ("audit.key", DATABASE, "bundles/x/model.txt")]
    ignored = subprocess.run(
        ["git", "check-ignore", *files],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert ignored.stdout.split() == files
