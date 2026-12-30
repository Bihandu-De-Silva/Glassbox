"""Turn a raw file into checked data, and record where it came from: `glassbox data prepare`."""

import hashlib
import json
from pathlib import Path
from typing import Any

from glassbox.config import DataSource
from glassbox.data.raw import count_undocumented, read_checked
from glassbox.validation import TableError

LINEAGE = "lineage.json"


def prepare(source: DataSource) -> dict[str, Any]:
    """Check the raw file and write its lineage. Return the lineage, which holds counts only."""
    try:
        content = source.file.read_bytes()
    except FileNotFoundError:
        raise ValueError(f"{source.file}: no such file. {source.how_to_get}.") from None
    digest = hashlib.sha256(content).hexdigest()
    if source.sha256 not in (None, digest):
        raise TableError(
            str(source.file),
            [
                f"not the file this project was built on. Its SHA-256 is {digest}. Find out what "
                "changed before you enter this value in configs/data.yaml"
            ],
        )
    table = read_checked(content, str(source.file))

    lineage = {
        "file": source.file.name,
        "bytes": len(content),
        "sha256": digest,
        "rows": len(table),
        "undocumented_codes": count_undocumented(table),
    }
    interim = source.folder / "interim"
    interim.mkdir(parents=True, exist_ok=True)
    _write_json(interim / LINEAGE, lineage)
    return lineage


def _write_json(path: Path, values: dict[str, Any]) -> None:
    path.write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8", newline="\n")
