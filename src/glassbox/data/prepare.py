"""Turn a raw file into working data without gender and age: `glassbox data prepare`."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from glassbox.config import DataSettings
from glassbox.data.audit_vault import move_to_vault
from glassbox.data.clean import clean
from glassbox.data.raw import count_undocumented, read_checked
from glassbox.data.splits import MANIFEST, plan_splits, refuse_replacement, write_splits
from glassbox.validation import TableError

LINEAGE = "lineage.json"
CLEANING = "cleaning.json"
CUSTOMERS = "customers.parquet"


@dataclass(frozen=True)
class Prepared:
    """What was done. Holds counts and hashes only."""

    customers: Path  # The working data, without gender and age
    lineage: dict[str, Any]
    cleaning: dict[str, int]
    splits: dict[str, dict[str, Any]]


def prepare(settings: DataSettings, source_name: str) -> Prepared:
    """Check and clean the raw file, put gender and age aside, split the rest and write it all."""
    if source_name not in settings.sources:
        known = ", ".join(settings.sources)
        raise ValueError(f"{source_name}: no such source. Choose one of {known}.")
    source = settings.sources[source_name]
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
    cleaned, cleaning = clean(table)
    splits = plan_splits(cleaned, settings.splits, digest)
    # Before anything is written, so that the working data and the splits always belong together
    refuse_replacement(source.folder / "splits", splits)

    lineage = {
        "file": source.file.name,
        "bytes": len(content),
        "sha256": digest,
        "rows": len(table),
        "undocumented_codes": count_undocumented(table),
    }
    interim = source.folder / "interim"
    interim.mkdir(parents=True, exist_ok=True)
    working = move_to_vault(cleaned, source.folder / "vault")
    working.to_parquet(interim / CUSTOMERS, index=False)
    _write_json(interim / CLEANING, cleaning)
    _write_json(interim / LINEAGE, lineage)
    write_splits(source.folder / "splits", splits)
    return Prepared(interim / CUSTOMERS, lineage, cleaning, json.loads(splits[MANIFEST])["splits"])


def _write_json(path: Path, values: dict[str, Any]) -> None:
    path.write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8", newline="\n")
