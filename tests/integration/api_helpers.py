"""What the tests of the API share: two applications and how to send one."""

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from httpx2 import Response

from glassbox.config import load_sample_accounts

ROOT = Path(__file__).parents[2]
CONFIGS = ROOT / "configs"
AUDIT_KEY = "the-key-of-this-test-and-of-nothing-else"

ACCOUNTS = load_sample_accounts(CONFIGS / "sample_accounts.yaml").accounts
LOW_RISK: dict[str, object] = {"account_id": "SAMPLE-01", "requested_limit": 60_000}
HIGH_RISK: dict[str, object] = {"account_id": "SAMPLE-05", "requested_limit": 61_234.5}


def submit(client: TestClient, body: Any, key: str | None = None) -> Response:
    headers = {"Idempotency-Key": key or str(uuid4()), "Content-Type": "application/json"}
    return client.post("/v1/applications", content=json.dumps(body), headers=headers)


def assert_problem(response: Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    problem: dict[str, Any] = response.json()
    assert problem["status"] == status
    assert problem["code"] == code
    assert problem["detail"]
    return problem
