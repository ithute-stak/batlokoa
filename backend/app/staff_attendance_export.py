"""In-memory monthly attendance exports; callers must authorize and fetch records."""
from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

MAX_EMPLOYEES = 1000
NOTE = ("Africa/Maseru calendar month. Recorded duration excludes unclosed sessions; "
        "not payroll hours. Missing clock-ins do not prove absence. "
        "Blank values indicate unavailable or unconfigured records.")
HEADERS = ("Employee", "Employee ID", "Recorded hours", "Closed sessions", "Open sessions",
           "Scheduled days", "On time", "Late", "No clock-in", "Unknown shift",
           "Pending", "Not started", "Non-working", "Late minutes")


def _count(row, key):
    if row is None:
        return None
    value = row[key]
    if type(value) is not int or value < 0:
        raise ValueError("Invalid report count")
    return value


def _index(rows):
    if len(rows) > MAX_EMPLOYEES:
        raise ValueError("Export exceeds employee limit")
    result = {}
    for row in rows:
        from uuid import UUID
        key = str(UUID(row["employee_id"]))
        if key in result:
            raise ValueError("Duplicate employee in export")
        result[key] = row
    return result


def monthly_export_rows(attendance, punctuality=None):
    """Join both complete authorized reports by employee UUID, never by name."""
    hours = _index(attendance)
    shifts = _index(punctuality or [])
    ids = sorted(hours.keys() | shifts.keys())
    if len(ids) > MAX_EMPLOYEES:
        raise ValueError("Export exceeds employee limit")
    rows = []
    for key in ids:
        a, p = hours.get(key), shifts.get(key)
        name = (a or {}).get("employee_name") or (p or {}).get("employee_name") or "Unknown employee"
        if not isinstance(name, str) or len(name) > 200:
            raise ValueError("Invalid employee name")
        # Reject XML-invalid control characters; preserve valid Unicode.
        name = "".join(c for c in name if ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF
                       and ord(c) not in (0xFFFE, 0xFFFF))
        seconds = _count(a, "recorded_seconds")
        late_seconds = _count(p, "total_late_seconds")
        rows.append((name, key, None if seconds is None else seconds / 3600,
                     _count(a, "closed_sessions"), _count(a, "open_sessions"),
                     *(_count(p, k) for k in ("scheduled_days", "on_time", "late",
                        "no_recorded_clock_in", "unknown", "pending_clock_in",
                        "not_started", "not_scheduled")),
                     None if late_seconds is None else late_seconds / 60))
    return rows


def render_monthly_export(month, attendance, punctuality=None, *, format):
    if type(month) is not date or month.day != 1:
        raise ValueError("Invalid report month")
    rows = monthly_export_rows(attendance, punctuality)
    title = f"Batlokoa | Monthly attendance | {month:%Y-%m}"
    note = NOTE if punctuality is not None else NOTE + " Punctuality reporting is not enabled."
    buffer = BytesIO()
    if format == "xlsx":
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Monthly attendance"
        sheet.append([title])
        sheet.append([note])
        sheet.append(list(HEADERS))
        for values in rows:
            sheet.append(list(values))
            # Explicit text typing prevents formula injection through employee names.
            for column in (1, 2):
                sheet.cell(sheet.max_row, column).data_type = "s"
            for column in (3, 14):
                sheet.cell(sheet.max_row, column).number_format = "0.00"
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(HEADERS))
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(HEADERS))
        sheet["A1"].font = Font(size=16, bold=True, color="A71930")
        sheet["A2"].alignment = Alignment(wrap_text=True, vertical="center")
        sheet.row_dimensions[2].height = 32
        for cell in sheet[3]:
            cell.fill = PatternFill("solid", fgColor="A71930")
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(wrap_text=True)
        sheet.row_dimensions[3].height = 30
        for index, width in enumerate((32, 40, 17, 17, 16, 17, 12, 12, 17, 16, 12, 14, 16, 15), 1):
            sheet.column_dimensions[get_column_letter(index)].width = width
        sheet.freeze_panes = "C4"
        sheet.auto_filter.ref = f"A3:N{sheet.max_row}"
        workbook.save(buffer)
    elif format == "pdf":
        styles = getSampleStyleSheet()
        normal = styles["BodyText"].clone("AttendanceCell")
        normal.fontSize = 7
        normal.leading = 9
        normal.splitLongWords = True
        header = normal.clone("AttendanceHeader")
        header.textColor = colors.white
        header.fontName = "Helvetica-Bold"
        def cell(value, style=normal):
            if value is None:
                value = "—"
            elif isinstance(value, float):
                value = f"{value:.2f}"
            return Paragraph(escape(str(value)), style)
        table_rows = [[cell(v, header) for v in HEADERS]]
        table_rows.extend([[cell(v) for v in row] for row in rows])
        # Wide printable layout, with UUIDs retained for unambiguous identification.
        widths = [35, 38, 17, 17, 15, 16, 12, 11, 17, 16, 14, 14, 16, 16]
        table = Table(table_rows, colWidths=[w * mm for w in widths], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#A71930")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F3F3")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]))
        document = SimpleDocTemplate(buffer, pagesize=landscape(A4),
            leftMargin=10 * mm, rightMargin=10 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
            title=title, author="Batlokoa")
        document.build([Paragraph(escape(title), styles["Title"]),
                        Paragraph(escape(note), styles["BodyText"]), Spacer(1, 8), table])
    else:
        raise ValueError("Unsupported export format")
    return buffer.getvalue()
