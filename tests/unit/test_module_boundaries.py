"""The import rules must hold today, and must fail when somebody breaks them."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


def lint_imports(project: Path) -> subprocess.CompletedProcess[str]:
    program = "from importlinter.cli import lint_imports_command; lint_imports_command()"
    return subprocess.run(
        [sys.executable, "-c", program, "--no-cache"],
        cwd=project,
        env={**os.environ, "PYTHONPATH": str(project / "src"), "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "src", tmp_path / "src")
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    return tmp_path


def test_current_code_respects_every_boundary(project: Path) -> None:
    result = lint_imports(project)

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("module", "statement", "broken_rule"),
    [
        ("domain", "import glassbox.config", "domain imports nothing internal"),
        ("domain", "import pandas", "domain imports nothing internal"),
        ("features", "import glassbox.data.audit_vault", "never reach the protected"),
        ("modeling/train", "import glassbox.data.audit_vault", "never reach the protected"),
        ("api", "import glassbox.data.audit_vault", "never reach the protected"),
        ("modeling/train", "import glassbox.data.prepare", "never reach the protected"),
        ("modeling/train", "import glassbox.modeling.benchmark", "never reach the benchmark"),
        ("modeling/bundle", "import glassbox.modeling.benchmark", "never reach the benchmark"),
        ("ui", "import glassbox.store", "ui talks to the API over HTTP"),
        ("policy", "import glassbox.modeling", "policy imports only config, domain"),
    ],
)
def test_forbidden_import_is_rejected(
    project: Path, module: str, statement: str, broken_rule: str
) -> None:
    source = project / "src/glassbox" / module
    source = source / "__init__.py" if source.is_dir() else source.with_suffix(".py")
    source.write_text(source.read_text(encoding="utf-8") + statement + "\n", encoding="utf-8")

    result = lint_imports(project)

    assert result.returncode == 1, result.stdout + result.stderr
    broken = [line for line in result.stdout.splitlines() if line.rstrip().endswith("BROKEN")]
    assert any(broken_rule in line for line in broken), result.stdout


@pytest.mark.parametrize("module", ["features/builder", "modeling/train", "api/applications"])
def test_protected_attributes_are_rejected_through_a_detour(project: Path, module: str) -> None:
    package = project / "src/glassbox"
    (package / "modeling/detour.py").write_text("import glassbox.data.audit_vault\n")
    (package / f"{module}.py").write_text("import glassbox.modeling.detour\n")

    result = lint_imports(project)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "glassbox.modeling.detour -> glassbox.data.audit_vault" in result.stdout
