"""Measuring the groups of a real bundle: which door is opened, and what leaves through it."""

import json
from pathlib import Path

from training import make_dataset, small_bundle

from glassbox.domain import Attribute
from glassbox.fairness.audit import audit_model


def test_the_audit_logs_that_it_opened_the_vault_and_returns_aggregates_only(
    tmp_path: Path,
) -> None:
    data = make_dataset(tmp_path)

    result = audit_model(
        small_bundle(), data, tmp_path / "vault", source="synthetic", part="policy", seed=0
    ).result

    assert result.rows == 600
    assert result.model_sha256 == small_bundle().manifest.files["model.txt"]
    log = (tmp_path / "vault/openings.jsonl").read_text(encoding="utf-8").splitlines()
    [opening] = [json.loads(line) for line in log]
    assert opening["reason"].startswith("fairness of ")
    assert opening["rows"] == 600
    # Eleven groups with five metrics each, whatever the number of customers
    assert len(result.model_dump_json()) < 10_000
    assert sum(group.rows for group in result.comparison(Attribute.GENDER).groups) == 600
