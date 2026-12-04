import asyncio
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from backend.app import staff_registration_readiness_routes as readiness
from backend.app import offline_registration_certification_routes as command
from backend.app.staff_authorization import VerifiedStaffIdentity


@pytest.mark.parametrize("role,active,has_branch,wide", [
    ("BORROWER", True, True, False),
    ("LOAN_OFFICER", False, True, False),
    ("LOAN_OFFICER", True, False, False),
    ("LOAN_OFFICER", True, True, True),
])
def test_readiness_denies_staff_without_registration_scope(monkeypatch, role, active, has_branch, wide):
    staff = VerifiedStaffIdentity(
        user_id=uuid4(), company_id=uuid4(), role=role, active=active,
        branch_ids=frozenset({uuid4()} if has_branch else set()),
        company_wide_scope=wide,
    )
    config = SimpleNamespace(
        public_origin="https://synthetic.example",
        store=SimpleNamespace(resolve=lambda _: SimpleNamespace(access_token="synthetic")),
        verifier=SimpleNamespace(verify=lambda _: staff),
    )
    monkeypatch.setattr(readiness, "_config", lambda _: config)
    monkeypatch.setattr(readiness, "_same_origin", lambda *_: True)
    network = Mock(side_effect=AssertionError("Forbidden upstream call"))
    monkeypatch.setattr(readiness.httpx, "Client", network)
    response = asyncio.run(readiness.registration_readiness(SimpleNamespace(cookies={})))
    assert response.status_code == 403
    assert b"FORBIDDEN_STAFF_SCOPE" in response.body
    network.assert_not_called()


def test_non_ascii_csrf_denied_before_verification(monkeypatch):
    config = SimpleNamespace(
        public_origin="https://synthetic.example",
        store=SimpleNamespace(resolve=lambda _: SimpleNamespace(csrf_token="synthetic-csrf")),
        verifier=Mock(),
    )
    monkeypatch.setattr(command, "_same_origin", lambda *_: True)
    request = SimpleNamespace(cookies={}, headers={"x-csrf-token": "invalid-é"})
    response = asyncio.run(command.forward_registration_request(
        request, config, independently_approved_release=True))
    assert response.status_code == 403
    assert b"CSRF_REJECTED" in response.body
    config.verifier.verify.assert_not_called()
