from datetime import date
from io import BytesIO
from uuid import UUID

import pytest
from openpyxl import load_workbook

from backend.app.staff_attendance_export import monthly_export_rows, render_monthly_export

MONTH = date(2026, 11, 1)


def attendance(i=1, name="Employee A"):
    return dict(employee_id=str(UUID(int=i)), employee_name=name,
                recorded_seconds=5400, closed_sessions=1, open_sessions=0)


def punctuality(i=1):
    return dict(employee_id=str(UUID(int=i)), employee_name="Roster employee",
                scheduled_days=2, on_time=1, late=1, no_recorded_clock_in=0,
                unknown=0, pending_clock_in=0, not_started=0, not_scheduled=1,
                total_late_seconds=90)


def test_combines_by_id_and_preserves_unavailable_values():
    rows = monthly_export_rows([attendance(1), attendance(2)], [punctuality(1), punctuality(3)])
    assert len(rows) == 3
    assert rows[0][2] == 1.5
    assert rows[0][-1] == 1.5
    assert rows[1][5] is None
    assert rows[2][2] is None
    assert rows[2][5] == 2


@pytest.mark.parametrize("name", ["=1+1", "+SUM(A1)", "@SUM(A1)", "-1", "A & <B>"])
def test_excel_name_is_literal_and_duration_numeric(name):
    payload = render_monthly_export(MONTH, [attendance(name=name)], [punctuality()], format="xlsx")
    sheet = load_workbook(BytesIO(payload)).active
    assert sheet["A4"].value == name
    assert sheet["A4"].data_type == "s"
    assert sheet["C4"].value == 1.5
    assert sheet["N4"].value == 1.5
    assert sheet.freeze_panes == "C4"
    assert sheet.auto_filter.ref == "A3:N4"


@pytest.mark.parametrize("count", [0, 1, 100])
def test_pdf_generation_with_empty_and_multipage_data(count):
    payload = render_monthly_export(MONTH,
        [attendance(i + 1, "Employee & <name>") for i in range(count)], format="pdf")
    assert payload.startswith(b"%PDF-")
    assert payload.rstrip().endswith(b"%%EOF")


def test_missing_punctuality_is_blank_not_zero():
    sheet = load_workbook(BytesIO(render_monthly_export(
        MONTH, [attendance()], format="xlsx"))).active
    assert sheet["F4"].value is None
    assert "not enabled" in sheet["A2"].value


def test_reject_duplicate_invalid_and_oversized_records():
    with pytest.raises(ValueError):
        monthly_export_rows([attendance(), attendance()])
    with pytest.raises(ValueError):
        monthly_export_rows([dict(attendance(), recorded_seconds=-1)])
    with pytest.raises(ValueError):
        monthly_export_rows([attendance(i + 1) for i in range(1001)])
    with pytest.raises(ValueError):
        render_monthly_export(date(2026, 11, 2), [], format="pdf")
    with pytest.raises(ValueError):
        render_monthly_export(MONTH, [], format="csv")
