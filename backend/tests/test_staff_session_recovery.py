"""Regression tests for temporary verification failures and local logout."""
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

from backend.app import staff_login_routes as routes
from backend.app.loanhub_staff_verifier import (
    StaffVerificationTemporary, StaffVerificationUnavailable,
)
from backend.app.staff_authorization import VerifiedStaffIdentity


@pytest.fixture
def context(monkeypatch):
    store = routes.StagingStaffSessionStore()
    session, csrf = store.issue("test-token", 600)
    verifier = Mock()
    cfg = SimpleNamespace(store=store, verifier=verifier,
                          public_origin="https://attendance.test")
    request = SimpleNamespace(
        cookies={routes.COOKIE: session, routes.CSRF_COOKIE: csrf},
        headers={"origin": cfg.public_origin, "x-csrf-token": csrf},
    )
    monkeypatch.setattr(routes, "_config", lambda _: cfg)
    audit = Mock()
    monkeypatch.setattr(routes, "_record_logout_event", audit)
    return cfg, request, session, audit


def test_temporary_verification_preserves_session(context):
    cfg, request, session, _ = context
    cfg.verifier.verify.side_effect = StaffVerificationTemporary()
    assert routes.staff_session(request).status_code == 503
    assert cfg.store.resolve(session) is not None
    cfg.verifier.verify.side_effect = None
    cfg.verifier.verify.return_value = VerifiedStaffIdentity(
        UUID(int=1), UUID(int=2), "COMPANY_OWNER", True, frozenset(), True)
    assert routes.staff_session(request).status_code == 200


def test_invalid_verification_revokes_session(context):
    cfg, request, session, _ = context
    cfg.verifier.verify.side_effect = StaffVerificationUnavailable()
    assert routes.staff_session(request).status_code == 401
    assert cfg.store.resolve(session) is None


def test_logout_already_revoked_session(context):
    cfg, request, session, audit = context
    cfg.store.revoke(session)
    request.headers.pop("x-csrf-token")
    response = routes.staff_logout(request)
    assert response.status_code == 200
    assert len([v for k, v in response.raw_headers
                if k == b"set-cookie" and b"Max-Age=0" in v]) == 2
    audit.assert_not_called()


def test_logout_active_session(context):
    cfg, request, session, audit = context
    assert routes.staff_logout(request).status_code == 200
    assert cfg.store.resolve(session) is None
    audit.assert_called_once()
    assert routes.staff_logout(request).status_code == 200
    audit.assert_called_once()


@pytest.mark.parametrize("csrf", ["", "wrong", "é"])
def test_logout_active_session_requires_csrf(context, csrf):
    cfg, request, session, audit = context
    request.headers["x-csrf-token"] = csrf
    assert routes.staff_logout(request).status_code == 403
    assert cfg.store.resolve(session) is not None
    audit.assert_not_called()


@pytest.mark.parametrize("revoked", [False, True])
def test_logout_requires_same_origin(context, revoked):
    cfg, request, session, audit = context
    if revoked:
        cfg.store.revoke(session)
    request.headers["origin"] = "https://foreign.test"
    assert routes.staff_logout(request).status_code == 403
    assert (cfg.store.resolve(session) is None) == revoked
    audit.assert_not_called()
