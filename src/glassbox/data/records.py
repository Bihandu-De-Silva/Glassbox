"""Facts about the working copy, and logs of who opened something that is normally closed."""

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path


def git_state() -> tuple[str, bool]:
    """Return the current commit, and whether the working copy differs from it."""
    return _git("rev-parse", "HEAD").strip(), bool(_git("status", "--porcelain"))


def record_opening(log: Path, reason: str, **facts: str | int) -> None:
    """Add one line to a log: when, why and at which commit. Pass no content of the data."""
    if not reason.strip():
        raise ValueError("opening this needs a stated reason")
    entry = {
        "opened_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "reason": reason.strip(),
        "git_sha": git_state()[0],
        **facts,
    }
    with log.open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(entry) + "\n")


def _git(*arguments: str) -> str:
    try:
        result = subprocess.run(  # noqa: S603
            ["git", *arguments],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        raise ValueError(
            "this records its Git commit, so run it inside a clone with Git installed"
        ) from None
    return result.stdout
