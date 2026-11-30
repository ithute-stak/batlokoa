"""Production workforce context contract: signed tokens and scoped responses."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from backend.app.loanhub_staff_verifier import (
    LoanHubStaffVerifier, StaffVerificationUnavailable, StaffVerificationTemporary,
)


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def context(key):
    user, company, branch = uuid4(), uuid4(), uuid4()
    token = jwt.encode({"user_id": str(user), "token_type": "access",
                        "session_jti": "test-session",
                        "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
                       key, algorithm="RS256")
    body = {"user_id": str(user), "company_id": str(company),
            "role": "LOAN_OFFICER", "branch_id": str(branch),
            "staff_authorized": True}
    return user, company, branch, token, body


def verify(key, context, status=200):
    user, company, branch, token, body = context
    def handler(request):
        assert request.url.path == "/api/v1/auth/staff-context"
        assert request.url.params["company_id"] == str(company)
        assert request.headers["authorization"] == "Bearer " + token
        return httpx.Response(status, json=body)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return LoanHubStaffVerifier(origin="https://api.loanhub.co.ls",
            public_key=key.public_key(), batlokoa_company_id=company,
            client=client, use_staff_context=True).verify(token)


def test_branch_staff(key, context):
    identity = verify(key, context)
    assert identity.user_id == context[0]
    assert identity.company_id == context[1]
    assert identity.branch_ids == frozenset({context[2]})
    assert not identity.company_wide_scope


def test_owner_company_scope(key, context):
    context[-1].update(role="COMPANY_OWNER", branch_id=None)
    assert verify(key, context).company_wide_scope


@pytest.mark.parametrize("field,value", [
    ("staff_authorized", False), ("staff_authorized", "true"),
    ("user_id", str(uuid4())), ("company_id", str(uuid4())),
    ("role", "SUPERADMIN"), ("role", "BORROWER"),
    ("branch_id", None), ("branch_id", "invalid"),
])
def test_invalid_context(key, context, field, value):
    context[-1][field] = value
    with pytest.raises(StaffVerificationUnavailable):
        verify(key, context)


@pytest.mark.parametrize("status", [401, 403, 404])
def test_denial_never_falls_back(key, context, status):
    with pytest.raises(StaffVerificationUnavailable):
        verify(key, context, status)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_temporary_unavailability(key, context, status):
    with pytest.raises(StaffVerificationTemporary):
        verify(key, context, status)


def test_legacy_exception_cannot_combine(key, context):
    with pytest.raises(ValueError):
        LoanHubStaffVerifier(origin="https://api.loanhub.co.ls",
            public_key=key.public_key(), batlokoa_company_id=context[1],
            use_staff_context=True, allow_unverified_company_owner=True)
