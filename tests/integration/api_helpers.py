"""What the tests of the API share: two applications and how to send one."""

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from httpx2 import Response

ROOT = Path(__file__).parents[2]
CONFIGS = ROOT / "configs"
AUDIT_KEY = "the-key-of-this-test-and-of-nothing-else"

LOW_RISK: dict[str, object] = {
    "requested_limit": 60_000,
    "current_limit": 50_000,
    "latest_bill": 5_000,
    "previous_bill": 4_500,
    "earlier_bill": 4_000,
    "latest_payment": 4_500,
    "previous_payment": 4_000,
    "months_late": 0,
    "months_late_before": 0,
}
HIGH_RISK: dict[str, object] = {
    "requested_limit": 60_000,
    "current_limit": 50_000,
    "latest_bill": 48_123.45,
    "previous_bill": 46_000,
    "earlier_bill": 44_000,
    "latest_payment": 0,
    "previous_payment": 500,
    "months_late": 2,
    "months_late_before": 1,
}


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
