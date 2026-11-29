"""Regression coverage for the dedicated company-bound attendance directory."""
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import httpx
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


def test_roster_names_are_display_only(context):
    request, _, directory, _ = context
    directory.employees.return_value = (
        VerifiedStaffIdentity(EMPLOYEE, COMPANY, "loan_officer", True,
                              frozenset(), display_name="Synthetic Employee"),
    )
    response = routes.owner_work_roster_employees(request)
    assert response.status_code == 200
    assert json.loads(response.body)["employees"] == [
        {"employee_id": str(EMPLOYEE), "name": "Synthetic Employee",
         "role": "LOAN_OFFICER"}]


def test_owner_report_labels_use_scoped_directory(context, monkeypatch):
    request, _, directory, _ = context
    branch = UUID(int=10)
    directory.employees.return_value = (
        VerifiedStaffIdentity(EMPLOYEE, COMPANY, "loan_officer", True,
                              frozenset(), display_name="Synthetic Employee"),
        VerifiedStaffIdentity(UUID(int=4), COMPANY, "loan_officer", False,
                              frozenset(), display_name="Inactive Employee"),
    )
    upstream = Mock(return_value=httpx.Response(200, json=[
        {"id": str(branch), "company_id": str(COMPANY), "name": "Test Branch"}]))
    monkeypatch.setattr(routes, "call_loanhub", upstream)
    employees, branches = routes._owner_alert_labels(request, OWNER, "owner-token")
    assert employees == {EMPLOYEE: "Synthetic Employee"}
    assert branches == {branch: "Test Branch"}
    upstream.assert_called_once_with(request, method="GET",
        path="/api/v1/branches/?limit=100", token="owner-token", company_id=COMPANY)


@pytest.mark.parametrize("value", [None, " Test Employee ", "", 123, "x" * 201])
def test_directory_optional_display_name(value):
    from backend.app.staff_morning_loanhub_directory import LoanHubMorningDirectory

    def upstream(request):
        return httpx.Response(200, json={
            "company_id": str(COMPANY), "complete": True,
            "employees": [{"employee_id": str(EMPLOYEE),
                "company_id": str(COMPANY), "role": "loan_officer",
                "active": True, "display_name": value}],
        })

    with httpx.Client(transport=httpx.MockTransport(upstream)) as client:
        directory = LoanHubMorningDirectory(origin="https://directory.test",
            company_id=COMPANY, token="d" * 32, client=client)
        if value == 123 or value == "x" * 201:
            with pytest.raises(ValueError):
                directory.employees(company_id=COMPANY, limit=100)
        else:
            result = directory.employees(company_id=COMPANY, limit=100)
            assert len(result) == 1
            assert result[0].display_name == (value.strip() or None if value is not None else None)
