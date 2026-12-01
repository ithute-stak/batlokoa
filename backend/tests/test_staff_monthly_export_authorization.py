from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock
from uuid import UUID

import pytest

from backend.app import staff_attendance_routes as routes
from backend.app.staff_attendance_store import AttendanceStore
from backend.app.staff_authorization import VerifiedStaffIdentity, StaffAccessDenied

MONTH = date(2025, 1, 1)
COMPANY_A = UUID(int=1)
COMPANY_B = UUID(int=2)


def identity(company=COMPANY_A, role="COMPANY_OWNER", active=True, wide=True):
    return VerifiedStaffIdentity(UUID(int=3), company, role, active, frozenset(), wide)


@pytest.mark.parametrize("actor", [
    None, identity(role="LOAN_OFFICER"), identity(role="COMPANY_ADMIN"),
    identity(active=False), identity(wide=False),
])
def test_monthly_store_denies_before_database_access(actor):
    connect = Mock(side_effect=AssertionError("Unauthorized database access"))
    store = AttendanceStore(connect)
    with pytest.raises(StaffAccessDenied):
        store.owner_monthly_summary(actor, month=MONTH)
    connect.assert_not_called()


@pytest.mark.parametrize("company", [COMPANY_A, COMPANY_B])
def test_monthly_store_binds_verified_company_to_query(company):
    connect = MagicMock()
    cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = []
    result = AttendanceStore(connect).owner_monthly_summary(identity(company), month=MONTH)
    sql, params = cursor.execute.call_args.args
    assert "WHERE company_id=%s" in sql
    assert params[2] == company
    assert (COMPANY_B if company == COMPANY_A else COMPANY_A) not in params
    assert result["rows"] == []


@pytest.fixture
def endpoint(monkeypatch):
    connect = Mock(side_effect=AssertionError("Denied export accessed database"))
    store = AttendanceStore(connect)
    state = SimpleNamespace(staff_attendance_store=store,
        staff_attendance_enabled=True, owner_attendance_reports_enabled=True)
    request = SimpleNamespace(app=SimpleNamespace(state=state))
    monkeypatch.setattr(routes, "_config", lambda _: SimpleNamespace(public_origin="https://example.test"))
    monkeypatch.setattr(routes, "safe_staff_read_origin", lambda *_: True)
    return request, connect


@pytest.mark.parametrize("status", [401, 403])
def test_export_propagates_verified_owner_denial(monkeypatch, endpoint, status):
    request, connect = endpoint
    denial = routes.fail("DENIED", status)
    authorize = Mock(return_value=(None, None, denial))
    monkeypatch.setattr(routes, "owner_context", authorize)
    response = routes.owner_monthly_export(request, MONTH, "pdf")
    assert response.status_code == status
    authorize.assert_called_once_with(request, require_verified=True)
    connect.assert_not_called()


def test_export_rejects_unsafe_origin(monkeypatch, endpoint):
    request, connect = endpoint
    monkeypatch.setattr(routes, "safe_staff_read_origin", lambda *_: False)
    authorize = Mock(side_effect=AssertionError("Unsafe origin reached authorization"))
    monkeypatch.setattr(routes, "owner_context", authorize)
    assert routes.owner_monthly_export(request, MONTH, "xlsx").status_code == 403
    connect.assert_not_called()


def test_export_disabled_before_authorization(monkeypatch, endpoint):
    request, connect = endpoint
    request.app.state.owner_attendance_reports_enabled = False
    authorize = Mock(side_effect=AssertionError("Disabled export reached authorization"))
    monkeypatch.setattr(routes, "owner_context", authorize)
    assert routes.owner_monthly_export(request, MONTH, "pdf").status_code == 503
    connect.assert_not_called()


def test_export_rejects_mismatched_shift_company(monkeypatch, endpoint):
    request, connect = endpoint
    request.app.state.owner_work_shifts_enabled = True
    store = request.app.state.staff_attendance_store
    monkeypatch.setattr(store, "owner_monthly_summary", Mock(return_value={
        "month": MONTH.isoformat(), "rows": [], "next_after": None}))
    monkeypatch.setattr(routes, "owner_context",
        lambda *args, **kwargs: (SimpleNamespace(access_token="test"), identity(), None))
    shifts = Mock()
    monkeypatch.setattr(routes, "_shift_context",
        lambda _: (shifts, None, identity(COMPANY_B), None))
    assert routes.owner_monthly_export(request, MONTH, "xlsx").status_code == 403
    shifts.read_monthly_punctuality.assert_not_called()
    connect.assert_not_called()
