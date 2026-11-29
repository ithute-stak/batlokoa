"""Regression coverage for the dedicated company-bound attendance directory."""
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

from backend.app import staff_attendance_routes as routes
from backend.app.staff_authorization import VerifiedStaffIdentity

COMPANY = UUID(int=1)
OWNER = VerifiedStaffIdentity(UUID(int=2), COMPANY, "COMPANY_OWNER", True, frozenset(), True)
EMPLOYEE = UUID(int=3)
DAY = date(2026, 11, 29)


def member(company=COMPANY, active=True, role="loan_officer"):
    return VerifiedStaffIdentity(EMPLOYEE, company, role, active, frozenset())


@pytest.fixture
def context(monkeypatch):
    directory = Mock()
    directory.employees.return_value = (member(),)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        staff_attendance_employee_directory=directory)))
    store = Mock()
    store.set_day.return_value = True
    store.set_shift.return_value = True
    authorize = Mock(return_value=(store, None, OWNER, None))
    monkeypatch.setattr(routes, "_roster_context", authorize)
    monkeypatch.setattr(routes, "_shift_context", authorize)
    monkeypatch.setattr(routes, "call_loanhub", Mock(side_effect=AssertionError(
        "General staff endpoint must not be used for roster operations")))
    return request, store, directory, authorize


def test_roster_list_uses_scoped_directory(context):
    request, _, directory, authorize = context
    response = routes.owner_work_roster_employees(request)
    assert response.status_code == 200
    assert json.loads(response.body)["employees"] == [
        {"employee_id": str(EMPLOYEE), "name": None, "role": "LOAN_OFFICER"}]
    directory.employees.assert_called_once_with(company_id=COMPANY, limit=100)
    authorize.assert_called_once_with(request)


def write(request, shift):
    if shift:
        return routes.owner_set_work_shift(routes.WorkShiftDraft(
            employee_id=EMPLOYEE, work_date=DAY,
            starts_at=datetime(2026, 11, 29, 6, tzinfo=timezone.utc),
            ends_at=datetime(2026, 11, 29, 15, tzinfo=timezone.utc),
            grace_minutes=5), request)
    return routes.owner_set_work_roster(routes.WorkRosterDraft(
        employee_id=EMPLOYEE, work_date=DAY, scheduled_to_work=True), request)


@pytest.mark.parametrize("shift", [False, True])
def test_writes_use_verified_member(context, shift):
    request, store, directory, authorize = context
    assert write(request, shift).status_code == 200
    method = store.set_shift if shift else store.set_day
    actor, employee = method.call_args.args
    assert actor == OWNER
    assert employee.user_id == EMPLOYEE
    assert employee.company_id == COMPANY
    assert employee.role == "LOAN_OFFICER"
    assert employee.active is True
    authorize.assert_called_once_with(request, write=True)
    directory.employees.assert_called_once_with(company_id=COMPANY, limit=100)


@pytest.mark.parametrize("shift", [False, True])
@pytest.mark.parametrize("members,status", [
    ((), 403),
    ((member(active=False),), 403),
    ((member(company=UUID(int=9)),), 503),
    ((member(), member()), 503),
])
def test_writes_fail_closed(context, shift, members, status):
    request, store, directory, _ = context
    directory.employees.return_value = members
    assert write(request, shift).status_code == status
    store.set_day.assert_not_called()
    store.set_shift.assert_not_called()


@pytest.mark.parametrize("shift", [False, True])
def test_denied_owner_never_reaches_directory(context, shift):
    request, store, directory, authorize = context
    authorize.return_value = (None, None, None, routes.fail("DENIED", 403))
    assert write(request, shift).status_code == 403
    directory.employees.assert_not_called()
    store.set_day.assert_not_called()
    store.set_shift.assert_not_called()
