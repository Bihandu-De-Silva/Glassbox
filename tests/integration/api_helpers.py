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

LOW_RISK = {
    "contract_type": "cash",
    "requested_amount": 50_000,
    "annuity": 4_000,
    "income": 400_000,
    "goods_price": 50_000,
    "years_employed": 20,
}
HIGH_RISK = {
    "contract_type": "cash",
    "requested_amount": 1_500_000,
    "annuity": 90_000,
    "income": 61_234.56,
    "goods_price": 900_000,
    "years_employed": 0.1,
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
