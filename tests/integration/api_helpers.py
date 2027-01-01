"""What the tests of the API share: two applications and how to send one."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from glassbox.api.tokens import create_token
from glassbox.config import load_sample_accounts
from glassbox.domain import Decision, Role, StaffAccount
from glassbox.store import add_staff_account, get_decision, get_staff_account

ROOT = Path(__file__).parents[2]
CONFIGS = ROOT / "configs"
AUDIT_KEY = "the-key-of-this-test-and-of-nothing-else"

ACCOUNTS = load_sample_accounts(CONFIGS / "sample_accounts.yaml").accounts
LOW_RISK: dict[str, object] = {"account_id": "SAMPLE-01", "requested_limit": 60_000}
HIGH_RISK: dict[str, object] = {"account_id": "SAMPLE-05", "requested_limit": 61_234.5}


BORDERLINE: dict[str, object] = {**LOW_RISK, "requested_limit": 300_000}  # A large raise
ANNA, BEN = "anna.berg", "ben.roth"
REASON = "The bills of the last months were paid in full and on time."

Apply = Callable[[dict[str, object]], Decision]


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


def reload(engine: Engine, reference: str) -> Decision:
    with Session(engine) as session:
        decision = get_decision(session, reference)
    assert decision is not None
    return decision


class Officer:
    """Somebody who works through the API."""

    def __init__(self, client: TestClient, engine: Engine, name: str = ANNA) -> None:
        self._client = client
        self._headers = bearer(staff_token(engine, Role.OFFICER, name))

    def queue(self, query: str = "") -> list[dict[str, Any]]:
        answer = self._client.get(f"/v1/reviews{query}", headers=self._headers)
        assert answer.status_code == 200
        cases: list[dict[str, Any]] = answer.json()
        return cases

    def get(self, path: str) -> Response:
        return self._client.get(path, headers=self._headers)

    def open(self, case: UUID) -> dict[str, Any]:
        answer = self.get(f"/v1/reviews/{case}")
        assert answer.status_code == 200, answer.text
        view: dict[str, Any] = answer.json()
        return view

    def think(self, case: UUID, verdict: str, opened: str | None = None) -> Response:
        body = {"verdict": verdict, "opened": opened or self.open(case)["opened"]}
        url = f"/v1/reviews/{case}/preliminary"
        return self._client.post(url, headers=self._headers, json=body)

    def decide(self, case: UUID, verdict: str, **changes: object) -> Response:
        body: dict[str, object] = {"verdict": verdict, "category": "repayment_history"}
        opened = changes.pop("opened", None) or self.open(case)["opened"]
        body |= {"rationale": REASON, "opened": opened} | changes
        url = f"/v1/reviews/{case}/decision"
        return self._client.post(url, headers=self._headers, json=body)


class Customer:
    """The applicant behind one decision."""

    def __init__(self, client: TestClient, decision: Decision) -> None:
        self._client = client
        self._decision = decision
        now = decision.created_at
        self.headers = bearer(create_token(SecretStr(AUDIT_KEY), decision.reference, now))

    def contest(self, statement: object = "", case: UUID | None = None) -> Response:
        url = f"/v1/decisions/{case or self._decision.id}/contest"
        return self._client.post(url, headers=self.headers, json={"statement": statement})

    def status(self) -> dict[str, Any]:
        url = f"/v1/applications/{self._decision.reference}"
        answer: dict[str, Any] = self._client.get(url, headers=self.headers).json()
        return answer

    def explanation(self) -> Response:
        url = f"/v1/decisions/{self._decision.id}/explanation"
        return self._client.get(url, headers=self.headers)
