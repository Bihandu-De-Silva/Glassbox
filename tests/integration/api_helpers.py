"""What the tests of the API share: two applications and how to send one."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from glassbox.api.tokens import create_token
from glassbox.config import load_sample_accounts
from glassbox.domain import Role, StaffAccount
from glassbox.store import add_staff_account, get_staff_account

ROOT = Path(__file__).parents[2]
CONFIGS = ROOT / "configs"
AUDIT_KEY = "the-key-of-this-test-and-of-nothing-else"

ACCOUNTS = load_sample_accounts(CONFIGS / "sample_accounts.yaml").accounts
LOW_RISK: dict[str, object] = {"account_id": "SAMPLE-01", "requested_limit": 60_000}
HIGH_RISK: dict[str, object] = {"account_id": "SAMPLE-05", "requested_limit": 61_234.5}


def submit(client: TestClient, body: Any, key: str | None = None) -> Response:
    headers = {"Idempotency-Key": key or str(uuid4()), "Content-Type": "application/json"}
    return client.post("/v1/applications", content=json.dumps(body), headers=headers)


def staff_token(engine: Engine, role: Role = Role.OFFICER, name: str = "") -> str:
    """Return a token of a staff account, and create the account if it is missing."""
    username = name or f"test.{role}"
    with Session(engine) as session, session.begin():
        if get_staff_account(session, username) is None:
            account = StaffAccount(username=username, role=role, password_hash="none")  # noqa: S106
            add_staff_account(session, account, created_at=datetime.now(UTC))
    return create_token(SecretStr(AUDIT_KEY), username, datetime.now(UTC), role)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def assert_problem(response: Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    problem: dict[str, Any] = response.json()
    assert problem["status"] == status
    assert problem["code"] == code
    assert problem["detail"]
    return problem
