"""Five fixed parts of the customers, one for each kind of decision: spec section 5.5.

A split is a text file with one ID per line. `manifest.json` beside them says which data and
settings they come from and holds the hash of each list.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from glassbox.config import SplitSettings
from glassbox.data.clean import SAME_AS
from glassbox.data.columns import ID, LABEL
from glassbox.data.records import record_opening

MANIFEST = "manifest.json"
TEST = "test"
_LOG = "test_openings.jsonl"


class SplitError(ValueError):
    """The splits are missing, were changed, or would be replaced."""


def plan_splits(table: pd.DataFrame, settings: SplitSettings, data_sha256: str) -> dict[str, str]:
    """Return the content of every file, without writing one.

    Each split gets the same share of defaults. Rows that are equal in everything but the ID stay
    together, because otherwise a model could be tested on a row that it was trained on.
    """
    names = list(settings.shares)
    ends = np.cumsum(list(settings.shares.values()))[:-1]
    rng = np.random.default_rng(settings.seed)
    split_of = pd.Series(index=table.index, dtype="object")
    for _, rows in table.groupby(LABEL):  # Equal rows have equal labels.
        sizes = rows.groupby(SAME_AS).size()  # Sorted, so the order of the rows has no effect
        sizes = sizes.iloc[rng.permutation(len(sizes))]
        middle = (sizes.cumsum() - sizes / 2) / len(rows)
        part = pd.Series(np.searchsorted(ends, middle), index=sizes.index)
        split_of.loc[rows.index] = rows[SAME_AS].map(part).map(dict(enumerate(names)))

    files, described = {}, {}
    for name in names:
        rows = table[split_of == name]
        files[_file(name)] = "".join(f"{number}\n" for number in sorted(rows[ID]))
        described[name] = {
            "rows": len(rows),
            "defaults": int(rows[LABEL].sum()),
            "sha256": _sha256(files[_file(name)]),
        }
    manifest = {"data_sha256": data_sha256, **settings.model_dump(), "splits": described}
    return {**files, MANIFEST: json.dumps(manifest, indent=2) + "\n"}


def refuse_replacement(folder: Path, files: dict[str, str]) -> None:
    """Raise an error if other splits exist already."""
    path = folder / MANIFEST
    # The manifest is written last. Without one, an earlier attempt was interrupted.
    if path.exists() and path.read_text(encoding="utf-8") != files[MANIFEST]:
        raise SplitError(
            f"{folder}: holds splits of other data or other settings, and splits are never "
            "replaced. Results on new ones cannot be compared with earlier results. If that is "
            "what you want, delete the folder yourself."
        )


def write_splits(folder: Path, files: dict[str, str]) -> None:
    """Write the files. If the same splits exist already, nothing changes."""
    refuse_replacement(folder, files)
    if (folder / MANIFEST).exists():
        return
    folder.mkdir(parents=True, exist_ok=True)
    for name in sorted(files, key=lambda name: name == MANIFEST):
        (folder / name).write_text(files[name], encoding="utf-8", newline="\n")


def load_split(folder: Path, name: str, *, reason: str | None = None) -> pd.Index:
    """Return the IDs of one split. Opening `test` needs a reason, which is logged."""
    try:
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SplitError(f"{folder}: no splits. `glassbox data prepare` creates them") from None
    if name not in manifest["splits"]:
        raise SplitError(f"{name}: no such split. Choose one of {', '.join(manifest['splits'])}")
    path = folder / _file(name)
    content = path.read_text(encoding="utf-8")
    if _sha256(content) != manifest["splits"][name]["sha256"]:
        raise SplitError(f"{path}: does not match its hash in the manifest")
    if name == TEST:
        record_opening(folder / _LOG, reason or "")
    return pd.Index([int(line) for line in content.splitlines()], name=ID)


def _file(name: str) -> str:
    return f"{name}.txt"


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()
