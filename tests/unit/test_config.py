"""Settings are checked when they are read, not when they are first used."""

from pathlib import Path

import pytest
from policies import POLICY
from pydantic import ValidationError

from glassbox.config import (
    ConfigError,
    Environment,
    PolicyAssumptions,
    PolicySettings,
    load_policy_assumptions,
    load_service_settings,
)

CONFIGS = Path(__file__).parents[2] / "configs"
POLICY_FILE = CONFIGS / "policy.yaml"
SERVICE_FILE = CONFIGS / "service.yaml"
KEY = "k" * 32


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("AUDIT_KEY", "BUNDLE_DIR", "DATABASE_URL", "ENV"):
        monkeypatch.delenv(f"GLASSBOX_{name}", raising=False)
    monkeypatch.chdir(tmp_path)  # Away from any real .env file


def policy(**changes: object) -> PolicySettings:
    return PolicySettings.model_validate(POLICY.model_dump() | changes)


def test_committed_policy_holds_assumptions_only() -> None:
    assert type(load_policy_assumptions(POLICY_FILE)) is PolicyAssumptions


def test_committed_policy_matches_the_break_even_in_the_spec() -> None:
    assert load_policy_assumptions(POLICY_FILE).break_even == pytest.approx(0.182, abs=0.0005)


@pytest.mark.parametrize("changes", [{"t_low": 0.19}, {"t_high": 0.18}, {"margin": 0.4}])
def test_thresholds_on_one_side_of_break_even_are_rejected(changes: dict[str, float]) -> None:
    with pytest.raises(ValidationError, match="either side of break-even"):
        policy(**changes)


@pytest.mark.parametrize("threshold", ["t_low", "t_high"])
def test_threshold_may_equal_break_even(threshold: str) -> None:
    break_even = POLICY.break_even

    assert getattr(policy(**{threshold: break_even}), threshold) == break_even


def test_misspelled_policy_setting_is_rejected() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        policy(t_hihg=0.3)


def change_line(tmp_path: Path, source: Path, old: str, new: str) -> Path:
    """A copy of a committed file with one line changed."""
    text = source.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / source.name
    path.write_text(text.replace(old, new), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("margin: 0.10", "magrin: 0.10", r"policy\.yaml: magrin: Extra inputs"),
        ("margin: 0.10", "", r"policy\.yaml: margin: Field required"),
        ("margin: 0.10", "margin: low", r"policy\.yaml: margin: .* valid number"),
        ("share: 0.10", "share: 1", r"policy\.yaml: borderline_share: .* less than 1"),
        ("margin: 0.10", "margin: [", r"policy\.yaml: not valid YAML, line"),
    ],
)
def test_mistake_in_a_file_names_the_file_and_the_key(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        load_policy_assumptions(change_line(tmp_path, POLICY_FILE, old, new))


def test_missing_and_empty_files_are_named(tmp_path: Path) -> None:
    path = tmp_path / "policy.yaml"

    with pytest.raises(ConfigError, match=r"policy\.yaml: cannot be read"):
        load_policy_assumptions(path)
    path.touch()
    with pytest.raises(ConfigError, match=r"policy\.yaml: Input should be"):
        load_policy_assumptions(path)


def test_environment_wins_over_dotenv_and_dotenv_over_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", KEY)
    assert load_service_settings(SERVICE_FILE).bundle_dir == Path("bundles")

    (tmp_path / ".env").write_text("GLASSBOX_BUNDLE_DIR=from-dotenv\nOTHER_TOOL=1\n")
    assert load_service_settings(SERVICE_FILE).bundle_dir == Path("from-dotenv")

    monkeypatch.setenv("GLASSBOX_BUNDLE_DIR", "from-environment")
    assert load_service_settings(SERVICE_FILE).bundle_dir == Path("from-environment")


def test_demo_mode_must_be_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", KEY)
    assert load_service_settings(SERVICE_FILE).env is Environment.PRODUCTION

    monkeypatch.setenv("GLASSBOX_ENV", "demo")
    assert load_service_settings(SERVICE_FILE).env is Environment.DEMO

    monkeypatch.setenv("GLASSBOX_ENV", "dmeo")
    with pytest.raises(ConfigError, match="environment: GLASSBOX_ENV: Input should be"):
        load_service_settings(SERVICE_FILE)


def test_service_does_not_start_without_an_audit_key() -> None:
    with pytest.raises(ConfigError, match="environment: GLASSBOX_AUDIT_KEY: Field required"):
        load_service_settings(SERVICE_FILE)


def test_printed_settings_show_no_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", KEY)
    monkeypatch.setenv("GLASSBOX_DATABASE_URL", "postgresql://glassbox:hunter2@db/glassbox")

    settings = load_service_settings(SERVICE_FILE)

    assert settings.audit_key.get_secret_value() == KEY
    for shown in (str(settings), repr(settings), str(settings.model_dump())):
        assert KEY not in shown
        assert "hunter2" not in shown


def test_rejected_secret_is_not_shown(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", "too-short")
    with pytest.raises(ConfigError, match="GLASSBOX_AUDIT_KEY") as error:
        load_service_settings(SERVICE_FILE)
    assert "too-short" not in str(error.value)

    in_file = change_line(tmp_path, SERVICE_FILE, "bundle_dir: bundles", f"audit_key: {KEY}")
    with pytest.raises(ConfigError, match=r"service\.yaml: audit_key: Extra inputs") as error:
        load_service_settings(in_file)
    assert KEY not in str(error.value)
