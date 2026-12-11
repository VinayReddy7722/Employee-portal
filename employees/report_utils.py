import csv
import io
import re
import textwrap
import calendar
from collections import defaultdict
from datetime import datetime, timedelta, date
from decimal import Decimal, InvalidOperation
from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.styles import Font, Color, PatternFill, Alignment, Border, Side
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from reportlab.lib import colors


def _format_days(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0"
    if number.is_integer():
        return str(int(number))
    return f"{number:.1f}"


def _get_report_days(leave):
    """Days shown in reports; approved leaves use charged_days (includes bridge deductions)."""
    status = (getattr(leave, 'status', '') or '').strip().lower()
    if status == 'approved':
        charged = float(getattr(leave, 'charged_days', 0) or 0)
        if charged > 0:
            return charged
    return float(getattr(leave, 'total_days', 0) or 0)


def _get_month_days_for_report(leaves, employee=None, from_date=None, to_date=None):
    """
    Determine the total calendar days of the month for working days calculation:
    total days of that month - LOP leaves.
    """
    for d_val in [from_date, to_date]:
        if d_val:
            try:
                if isinstance(d_val, (date, datetime)):
                    return calendar.monthrange(d_val.year, d_val.month)[1]
                parsed = datetime.strptime(str(d_val).strip(), '%Y-%m-%d').date()
                return calendar.monthrange(parsed.year, parsed.month)[1]
            except (ValueError, TypeError):
                pass

    if employee:
        emp_leaves = [
            l for l in leaves
            if getattr(l, 'employee_id', None) == getattr(employee, 'pk', None)
            or getattr(l, 'employee', None) == employee
        ]
        for l in emp_leaves:
            if getattr(l, 'start_date', None):
                return calendar.monthrange(l.start_date.year, l.start_date.month)[1]

    for l in leaves:
        if getattr(l, 'start_date', None):
            return calendar.monthrange(l.start_date.year, l.start_date.month)[1]

    today = date.today()
    return calendar.monthrange(today.year, today.month)[1]


def _get_leave_paid_lop(leave):
    """
    Return (paid_days, lop_days) for a single LeaveApplication.
    """
    status = (getattr(leave, 'status', '') or '').strip().lower()
    total_days = _get_report_days(leave)

    if status == 'approved':
        p = float(getattr(leave, 'paid_days', 0) or 0)
        l = float(getattr(leave, 'lop_days', 0) or 0)
        if p > 0 or l > 0:
            return p, l
        parts = _extract_category_days(leave, total_days)
        return parts.get('Paid', 0.0), parts.get('LOP', 0.0)
    elif status in {'pending', 'cancel_requested'}:
        p = float(getattr(leave, 'paid_days', 0) or 0)
        l = float(getattr(leave, 'lop_days', 0) or 0)
        if p > 0 or l > 0:
            return p, l
        req_cat = str(getattr(leave, 'leave_category', '') or '').lower()
        if req_cat == 'lop':
            return 0.0, total_days
        elif req_cat == 'paid':
            return total_days, 0.0
        parts = _extract_category_days(leave, total_days)
        return parts.get('Paid', 0.0), parts.get('LOP', 0.0)
    return 0.0, 0.0


def _build_employee_leave_summary(leaves, from_date=None, to_date=None):
    summary = {}

    for leave in leaves:
        if leave.employee:
            employee_key = leave.employee_id
            employee_label = f"{leave.employee.employee_id} - {leave.employee.full_name}"
        else:
            employee_key = "unknown"
            employee_label = "N/A"

        if employee_key not in summary:
            summary[employee_key] = {
                'employee_id': leave.employee_id if leave.employee else None,
                'employee_obj': leave.employee if leave.employee else None,
                'employee': employee_label,
                'total_days': 0.0,
                'leave_types': defaultdict(int),
                'categories': defaultdict(float),
                'paid_leaves': 0.0,
                'lop_leaves': 0.0,
                'comp_off_leaves': 0.0,
                'working_days': 0.0,
            }

        row = summary[employee_key]
        total_days = _get_report_days(leave)
        row['total_days'] += total_days
        leave_type = leave.get_leave_type_display() if hasattr(leave, 'get_leave_type_display') else str(leave.leave_type)
        row['leave_types'][leave_type] += 1

        p_days, l_days = _get_leave_paid_lop(leave)
        row['paid_leaves'] += p_days
        row['lop_leaves'] += l_days

        # If the leave is pending or rejected, classify all days under that status in categories dict
        status = (getattr(leave, 'status', '') or '').strip().lower()
        if status in {'pending', 'rejected'}:
            category_parts = defaultdict(float)
            category_parts[status.title()] += total_days
        else:
            category_parts = _extract_category_days(leave, total_days)
        for key, value in category_parts.items():
            row['categories'][key] += value

    sorted_rows = sorted(summary.values(), key=lambda item: item['employee'])
    for row in sorted_rows:
        row['leave_types'] = dict(sorted(row['leave_types'].items(), key=lambda pair: pair[0]))
        row['categories'] = dict(sorted(row['categories'].items(), key=lambda pair: pair[0]))
        month_days = _get_month_days_for_report(leaves, employee=row.get('employee_obj'), from_date=from_date, to_date=to_date)
        row['working_days'] = max(0.0, float(month_days) - float(row['lop_leaves']))

    return sorted_rows


def _extract_category_days(leave, total_days):
    category_parts = defaultdict(float)
    breakdown = leave.get_date_breakdown() if hasattr(leave, 'get_date_breakdown') else ''
    breakdown = str(breakdown or '').strip()
    last_category = None

    if breakdown and breakdown not in {'N/A', 'None'}:
        if ': ' not in breakdown:
            category_parts[_normalize_category_name(breakdown)] += total_days
            return category_parts

        for part in breakdown.split(', '):
            if ': ' not in part:
                continue
            _, label = part.split(': ', 1)
            label = label.strip()
            parsed = _parse_breakdown_label(label)
            for category_name, amount in parsed.items():
                category_parts[category_name] += amount
                last_category = category_name

    assigned_days = sum(category_parts.values())
    remainder = round(total_days - assigned_days, 4)
    if remainder > 0:
        fallback_category = last_category or _fallback_category_name(leave)
        category_parts[fallback_category] += remainder
    elif assigned_days == 0 and total_days > 0:
        category_parts[_fallback_category_name(leave)] += total_days

    return category_parts


def _parse_breakdown_label(label):
    category_parts = defaultdict(float)

    split_match = re.match(r'^(Comp/Paid|Paid/LOP) \((\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)\)', label)
    if split_match:
        left_label, left_amount, right_amount = split_match.groups()
        left_category, right_category = left_label.split('/')
        category_parts[_normalize_category_name(left_category)] += float(left_amount)
        category_parts[_normalize_category_name(right_category)] += float(right_amount)
        return category_parts

    half_day_match = re.search(r'\((\d+(?:\.\d+)?)\)\s*$', label)
    amount = float(half_day_match.group(1)) if half_day_match else 1.0
    base_label = re.sub(r'\s*\((\d+(?:\.\d+)?)\)\s*$', '', label).strip()
    category_parts[_normalize_category_name(base_label)] += amount
    return category_parts


def _normalize_category_name(name):
    normalized = str(name or '').strip().lower()
    if normalized in {'lop', 'loss of pay'}:
        return 'LOP'
    if normalized in {'paid', 'paid leave'}:
        return 'Paid'
    if normalized in {'comp-off', 'comp off', 'comp/p', 'comp'}:
        return 'Comp-Off'
    if normalized == 'comp/paid':
        return 'Comp/Paid'
    if normalized == 'paid/lop':
        return 'Paid/LOP'
    return str(name or 'Other').strip().title()


def _fallback_category_name(leave):
    if getattr(leave, 'leave_type', '') == 'comp_off':
        return 'Comp-Off'
    leave_category = str(getattr(leave, 'leave_category', '') or '').lower()
    if leave_category == 'lop':
        return 'LOP'
    if leave_category == 'paid':
        return 'Paid'
    return 'Other'


def _ordinal_bridge_label(position):
    if not position or position < 1:
        return ''
    if 11 <= (position % 100) <= 13:
        suffix = 'th'
    else:
        suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(position % 10, 'th')
    return f'{position}{suffix} bridge leave'


def attach_leave_bridge_info(leave):
    """Attach bridge/sandwich metadata to a single leave application."""
    return _attach_bridge_info_to_leaves([leave])[0]


def format_leave_notification_details(leave, include_bridge_pattern=True):
    """Build days and bridge-pattern lines for leave notification emails."""
    enriched = attach_leave_bridge_info(leave)
    parts = []
    status = (getattr(enriched, 'status', '') or '').strip().lower()
    calendar_days = float(getattr(enriched, 'total_days', 0) or 0)

    if status == 'approved':
        charged = float(getattr(enriched, 'charged_days', 0) or 0)
        if charged > 0:
            parts.append(f"Total Days Deducted: {_format_days(charged)}")
        else:
            parts.append(f"Total Days: {_format_days(calendar_days)}")
        if include_bridge_pattern and charged > calendar_days:
            parts.append(
                f"Bridge Days Included: {_format_days(charged - calendar_days)}"
            )
    else:
        parts.append(f"Days Calculated: {_format_days(calendar_days)}")

    if include_bridge_pattern and getattr(enriched, 'is_sandwich', False):
        bridge_info = ['Bridge Leave']
        bridge_label = getattr(enriched, 'bridge_position_label', '')
        if bridge_label:
            bridge_info.append(bridge_label)
        else:
            sandwich_count = getattr(enriched, 'sandwich_count', 0)
            if sandwich_count == 1:
                bridge_info.append('1st bridge pattern')
            elif sandwich_count > 1:
                bridge_info.append(f'{sandwich_count} bridge pattern')
        bridge_dates = getattr(enriched, 'bridge_dates_str', '')
        if bridge_dates:
            bridge_info.append(f'Bridge dates: {bridge_dates}')
        if getattr(enriched, 'is_sandwich_applied', False):
            bridge_info.append('Sandwich rule applied')
        parts.append('Bridge Pattern: ' + '; '.join(bridge_info))

    return '\n'.join(parts)


def _attach_bridge_info_to_leaves(leaves):
    """Attach bridge/sandwich metadata used by leave list and report exports."""
    from .models import LeaveApplication
    from .leave_utils import is_split_sandwich

    attached = []
    for leave in leaves:
        leave.is_sandwich = leave.is_sandwich_leave

        split_result = is_split_sandwich(
            leave.employee, leave.start_date, leave.end_date, current_leave=leave
        )
        leave.is_split_sandwich = split_result[0]
        leave.bridge_days = split_result[1]
        leave.bridge_side = split_result[2] or ''
        leave.bridge_dates_str = (
            ', '.join(d.strftime('%b %d') for d in split_result[3]) if split_result[3] else ''
        )

        if leave.is_sandwich:
            year = leave.start_date.year
            month = leave.start_date.month
            if 1 <= month <= 6:
                period_start = date(year, 1, 1)
                period_end = date(year, 6, 30)
                period_name = 'Jan-Jun'
            else:
                period_start = date(year, 7, 1)
                period_end = date(year, 12, 31)
                period_name = 'Jul-Dec'

            leave.period_name = period_name

            period_leaves = LeaveApplication.objects.filter(
                employee=leave.employee,
                status__in=['approved', 'pending', 'cancel_requested'],
                start_date__gte=period_start,
                start_date__lte=period_end,
            ).order_by('start_date', 'pk')

            bridge_position = 0
            sandwich_count = 0
            for app in period_leaves:
                if not app.is_sandwich_leave:
                    continue
                sandwich_count += 1
                if app.pk == leave.pk:
                    bridge_position = sandwich_count

            leave.sandwich_count = sandwich_count
            leave.bridge_position = bridge_position
            leave.bridge_position_label = _ordinal_bridge_label(bridge_position)
        else:
            leave.sandwich_count = 0
            leave.bridge_position = 0
            leave.bridge_position_label = ''
            leave.period_name = ''

        attached.append(leave)

    return attached


def _format_bridge_pattern(leave):
    if not getattr(leave, 'is_sandwich', False):
        return ''

    parts = ['Bridge Leave']
    bridge_label = getattr(leave, 'bridge_position_label', '')
    if bridge_label:
        parts.append(bridge_label)
    else:
        sandwich_count = getattr(leave, 'sandwich_count', 0)
        if sandwich_count == 1:
            parts.append('1st bridge pattern')
        elif sandwich_count > 1:
            parts.append(f'{sandwich_count} bridge pattern')

    bridge_dates = getattr(leave, 'bridge_dates_str', '')
    if bridge_dates:
        parts.append(f'Bridge dates: {bridge_dates}')

    if getattr(leave, 'is_sandwich_applied', False):
        parts.append('Sandwich rule applied')

    report_days = _get_report_days(leave)
    calendar_days = float(getattr(leave, 'total_days', 0) or 0)
    if report_days > calendar_days:
        bridge_extra = report_days - calendar_days
        parts.append(
            f'{_format_days(report_days)} days deducted '
            f'(incl. {_format_days(bridge_extra)} bridge day(s))'
        )

    return '; '.join(parts)


def _format_leave_type_display(leave):
    leave_type_display = (
        leave.get_leave_type_display()
        if hasattr(leave, 'get_leave_type_display')
        else str(leave.leave_type)
    )
    if getattr(leave, 'is_half_day', False):
        half_day_info = (
            f" (Half Day on {leave.half_day_date})" if leave.half_day_date else " (Half Day)"
        )
        leave_type_display += half_day_info
    return leave_type_display


def _format_leave_category(leave):
    category = leave.get_date_breakdown() if hasattr(leave, 'get_date_breakdown') else 'N/A'
    status = (getattr(leave, 'status', '') or '').strip()
    if status:
        if status.lower() in {'pending', 'rejected'}:
            return status.title()
        return f"{category} ({status.title()})"
    return category


def export_leaves_csv(leaves, from_date=None, to_date=None):
    leaves = _attach_bridge_info_to_leaves(list(leaves))
    summary_rows = _build_employee_leave_summary(leaves, from_date=from_date, to_date=to_date)
    emp_working_days_map = {item['employee_id']: item['working_days'] for item in summary_rows if item.get('employee_id')}

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(['Employee Summary (Filtered Range)'])
    writer.writerow(['Employee', 'Total Leave Days', 'Leave Type Counts', 'Paid Leaves', 'LOP Leaves', 'No. of Working Days'])
    for item in summary_rows:
        type_counts = ', '.join([f"{leave_type}: {count}" for leave_type, count in item['leave_types'].items()])
        writer.writerow([
            item['employee'],
            _format_days(item['total_days']),
            type_counts,
            _format_days(item['paid_leaves']),
            _format_days(item['lop_leaves']),
            _format_days(item['working_days']),
        ])

    writer.writerow([])
    writer.writerow([
        'Employee', 'Leave Type', 'Paid Leaves', 'LOP Leaves', 'Start Date', 'End Date', 'Days',
        'No. of Working Days', 'Status', 'Bridge Pattern', 'Reason', 'Admin Remarks'
    ])
    for leave in leaves:
        p_days, l_days = _get_leave_paid_lop(leave)
        rep_days = _get_report_days(leave)
        w_days = emp_working_days_map.get(
            getattr(leave, 'employee_id', None),
            max(0.0, _get_month_days_for_report([leave], leave.employee, from_date, to_date) - l_days)
        )
        writer.writerow([
            f"{leave.employee.employee_id} - {leave.employee.full_name}" if leave.employee else "N/A",
            _format_leave_type_display(leave),
            _format_days(p_days),
            _format_days(l_days),
            leave.start_date,
            leave.end_date,
            _format_days(rep_days),
            _format_days(w_days),
            leave.status,
            _format_bridge_pattern(leave),
            leave.reason,
            leave.admin_comment,
        ])
    output.seek(0)
    return output.getvalue()


def export_leaves_xlsx(leaves, from_date=None, to_date=None):
    leaves = _attach_bridge_info_to_leaves(list(leaves))
    summary_rows = _build_employee_leave_summary(leaves, from_date=from_date, to_date=to_date)
    emp_working_days_map = {item['employee_id']: item['working_days'] for item in summary_rows if item.get('employee_id')}

    wb = Workbook()
    ws = wb.active
    ws.title = "Leave Report"

    header_fill_summary = PatternFill(start_color="2E7D32", end_color="2E7D32", fill_type="solid")
    header_fill_detail = PatternFill(start_color="1976D2", end_color="1976D2", fill_type="solid")
    white_bold = Font(color="FFFFFF", bold=True, size=10)
    title_font = Font(bold=True, size=12, color="1F2937")
    red_font = Font(color="FF0000", bold=True)
    regular_font = Font(size=10)
    center_align = Alignment(horizontal="center", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center")
    thin_border = Border(
        left=Side(style='thin', color='E5E7EB'),
        right=Side(style='thin', color='E5E7EB'),
        top=Side(style='thin', color='E5E7EB'),
        bottom=Side(style='thin', color='E5E7EB')
    )

    # 1. Summary Section
    ws.append(['Employee Summary (Filtered Range)'])
    ws.cell(row=1, column=1).font = title_font

    summary_headers = ['Employee', 'Total Leave Days', 'Leave Type Counts', 'Paid Leaves', 'LOP Leaves', 'No. of Working Days']
    ws.append(summary_headers)
    for col_idx in range(1, len(summary_headers) + 1):
        cell = ws.cell(row=2, column=col_idx)
        cell.fill = header_fill_summary
        cell.font = white_bold
        cell.alignment = center_align if col_idx > 1 else left_align

    curr_row = 3
    for item in summary_rows:
        type_counts = ', '.join([f"{leave_type}: {count}" for leave_type, count in item['leave_types'].items()])
        ws.append([
            item['employee'],
            float(item['total_days']),
            type_counts,
            float(item['paid_leaves']),
            float(item['lop_leaves']),
            float(item['working_days']),
        ])
        for col_idx in range(1, len(summary_headers) + 1):
            cell = ws.cell(row=curr_row, column=col_idx)
            cell.font = regular_font
            cell.border = thin_border
            cell.alignment = center_align if col_idx in [2, 4, 5, 6] else left_align
            if col_idx == 5 and float(item['lop_leaves']) > 0:
                cell.font = red_font
        curr_row += 1

    # Blank row
    ws.append([])
    curr_row += 1

    # 2. Detailed Section
    ws.append(['Detailed Leave Records'])
    ws.cell(row=curr_row, column=1).font = title_font
    curr_row += 1

    detail_headers = [
        'Employee', 'Leave Type', 'Paid Leaves', 'LOP Leaves', 'Start Date', 'End Date',
        'Days', 'No. of Working Days', 'Status', 'Bridge Pattern', 'Reason', 'Admin Remarks'
    ]
    ws.append(detail_headers)
    detail_header_row = curr_row
    for col_idx in range(1, len(detail_headers) + 1):
        cell = ws.cell(row=detail_header_row, column=col_idx)
        cell.fill = header_fill_detail
        cell.font = white_bold
        cell.alignment = center_align if col_idx in [3, 4, 5, 6, 7, 8, 9] else left_align
    curr_row += 1

    for leave in leaves:
        p_days, l_days = _get_leave_paid_lop(leave)
        rep_days = _get_report_days(leave)
        w_days = emp_working_days_map.get(
            getattr(leave, 'employee_id', None),
            max(0.0, _get_month_days_for_report([leave], leave.employee, from_date, to_date) - l_days)
        )
        ws.append([
            f"{leave.employee.employee_id} - {leave.employee.full_name}" if leave.employee else "N/A",
            _format_leave_type_display(leave),
            float(p_days),
            float(l_days),
            str(leave.start_date) if leave.start_date else '',
            str(leave.end_date) if leave.end_date else '',
            float(rep_days),
            float(w_days),
            (leave.status or '').title(),
            _format_bridge_pattern(leave),
            leave.reason or '',
            leave.admin_comment or '',
        ])
        for col_idx in range(1, len(detail_headers) + 1):
            cell = ws.cell(row=curr_row, column=col_idx)
            cell.font = regular_font
            cell.border = thin_border
            cell.alignment = center_align if col_idx in [3, 4, 5, 6, 7, 8, 9] else left_align
            if col_idx == 4 and l_days > 0:
                cell.font = red_font
        curr_row += 1

    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val_str = str(cell.value or '')
            if '\n' in val_str:
                val_str = max(val_str.split('\n'), key=len)
            max_len = max(max_len, len(val_str))
        ws.column_dimensions[col_letter].width = max(min(max_len + 3, 45), 10)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output.getvalue()


def export_leaves_pdf(leaves, from_date=None, to_date=None):
    leaves = _attach_bridge_info_to_leaves(list(leaves))
    summary_rows = _build_employee_leave_summary(leaves, from_date=from_date, to_date=to_date)
    emp_working_days_map = {item['employee_id']: item['working_days'] for item in summary_rows if item.get('employee_id')}

    output = io.BytesIO()

    page_width, page_height = landscape(A4)
    p = canvas.Canvas(output, pagesize=landscape(A4))

    margin = 30
    usable_width = page_width - 2 * margin
    line_height = 11
    cell_padding = 5
    font_size = 8

    columns = [
        ('Employee',      0.15, 20),
        ('Leave Type',    0.07, 10),
        ('Paid Leaves',   0.06,  6),
        ('LOP Leaves',    0.06,  6),
        ('Start Date',    0.06, 10),
        ('End Date',      0.06, 10),
        ('Days',          0.04,  5),
        ('Working Days',  0.07,  8),
        ('Status',        0.06,  9),
        ('Bridge Pattern', 0.11, 16),
        ('Reason',        0.14, 20),
        ('Admin Remarks', 0.12, 16),
    ]

    col_widths = [usable_width * c[1] for c in columns]
    col_wraps  = [c[2]               for c in columns]
    col_labels = [c[0]               for c in columns]

    def wrap_cell(text, max_chars):
        text = str(text) if text else ''
        return textwrap.wrap(text, width=max_chars, break_long_words=True,
                             break_on_hyphens=False) or ['']

    def row_height(row_data):
        wrapped = [wrap_cell(row_data[i], col_wraps[i]) for i in range(len(col_widths))]
        n_lines = max(len(w) for w in wrapped)
        return n_lines * line_height + cell_padding * 2, wrapped

    def draw_header(y, header_fill=(0.15, 0.15, 0.15)):
        header_h = line_height + cell_padding * 2
        p.setFillColorRGB(*header_fill)
        p.rect(margin, y - cell_padding, usable_width, header_h, fill=1, stroke=0)
        p.setFillColorRGB(1, 1, 1)
        p.setFont("Helvetica-Bold", font_size)
        x = margin
        for idx, label in enumerate(col_labels):
            p.drawString(x + 4, y + 2, label)
            x += col_widths[idx]
        p.setFillColorRGB(0, 0, 0)
        return y - header_h - 3

    def draw_section_label(y, title, fill_rgb, text_rgb=(1, 1, 1)):
        section_h = 22
        p.setFillColorRGB(*fill_rgb)
        p.roundRect(margin, y - section_h + 2, usable_width, section_h, 4, fill=1, stroke=0)
        p.setFillColorRGB(*text_rgb)
        p.setFont("Helvetica-Bold", 9)
        p.drawString(margin + 8, y - 13, title)
        p.setFillColorRGB(0, 0, 0)
        return y - section_h - 10

    def draw_row(y, row_data, row_num, wrapped, rh, even_fill=(0.93, 0.93, 0.93), odd_fill=(1.0, 1.0, 1.0)):
        if row_num % 2 == 0:
            p.setFillColorRGB(*even_fill)
        else:
            p.setFillColorRGB(*odd_fill)
        p.rect(margin, y - rh + line_height, usable_width, rh, fill=1, stroke=0)

        p.setStrokeColorRGB(0.80, 0.80, 0.80)
        p.setLineWidth(0.3)
        p.line(margin, y - rh + line_height, margin + usable_width, y - rh + line_height)

        p.setFillColorRGB(0.1, 0.1, 0.1)
        p.setFont("Helvetica", font_size)
        x = margin
        for idx, lines in enumerate(wrapped):
            ty = y
            is_lop = False
            if idx == 3:  # LOP Leaves column
                try:
                    val = float(lines[0]) if lines and lines[0] else 0.0
                    if val > 0:
                        is_lop = True
                except (ValueError, TypeError):
                    pass

            if is_lop:
                p.setFillColorRGB(0.8, 0, 0)
            else:
                p.setFillColorRGB(0.1, 0.1, 0.1)

            for line in lines:
                p.drawString(x + 4, ty, line)
                ty -= line_height
            x += col_widths[idx]

        return y - rh - 1

    def draw_title(y, continued=False):
        title = "Leave Report" + (" (continued)" if continued else "")
        p.setFont("Helvetica-Bold", 13)
        p.setFillColorRGB(0.1, 0.1, 0.1)
        p.drawString(margin, y, title)
        p.setFont("Helvetica", 7)
        p.setFillColorRGB(0.5, 0.5, 0.5)
        stamp = f"Generated: {datetime.now().strftime('%d %b %Y, %I:%M %p')}"
        p.drawRightString(page_width - margin, y, stamp)
        p.setFillColorRGB(0, 0, 0)
        return y - 18

    def ensure_space(y, min_space):
        if y - min_space < 30:
            p.showPage()
            y = page_height - 30
            y = draw_title(y, continued=True)
        return y

    def draw_summary(y):
        y = ensure_space(y, 18)
        p.setFont("Helvetica-Bold", 10)
        p.setFillColorRGB(0.1, 0.1, 0.1)
        p.drawString(margin, y, "Employee Summary (Filtered Range)")
        y -= 24

        if not summary_rows:
            y = ensure_space(y, 10)
            p.setFont("Helvetica", 8)
            p.drawString(margin, y, "No leave records found for the selected filters.")
            return y - 8

        summary_columns = [
            ('Employee', 0.26, 30),
            ('Total Days', 0.10, 8),
            ('Leave Types', 0.24, 28),
            ('Paid Leaves', 0.12, 10),
            ('LOP Leaves', 0.12, 10),
            ('Working Days', 0.16, 12),
        ]
        summary_col_widths = [usable_width * c[1] for c in summary_columns]
        summary_wraps = [c[2] for c in summary_columns]
        summary_labels = [c[0] for c in summary_columns]

        def summary_row_height(row_data):
            wrapped = [wrap_cell(row_data[i], summary_wraps[i]) for i in range(len(summary_col_widths))]
            n_lines = max(len(w) for w in wrapped)
            return n_lines * line_height + cell_padding * 2, wrapped

        def draw_summary_header(y):
            header_h = line_height + cell_padding * 2
            p.setFillColorRGB(0.19, 0.56, 0.25)
            p.rect(margin, y - cell_padding, usable_width, header_h, fill=1, stroke=0)
            p.setFillColorRGB(1, 1, 1)
            p.setFont("Helvetica-Bold", font_size)
            x = margin
            for idx, label in enumerate(summary_labels):
                p.drawString(x + 4, y + 2, label)
                x += summary_col_widths[idx]
            p.setFillColorRGB(0, 0, 0)
            return y - header_h - 3

        y = ensure_space(y, line_height + cell_padding * 2 + 38)
        y = draw_section_label(y, "Summary Table", (0.19, 0.56, 0.25))
        y = draw_summary_header(y)

        row_num = 0
        for item in summary_rows:
            type_counts = ', '.join([f"{leave_type}: {count}" for leave_type, count in item['leave_types'].items()])
            summary_row = [
                item['employee'],
                _format_days(item['total_days']),
                type_counts,
                _format_days(item['paid_leaves']),
                _format_days(item['lop_leaves']),
                _format_days(item['working_days']),
            ]

            rh, wrapped = summary_row_height(summary_row)
            if y - rh < 30:
                p.showPage()
                y = page_height - 30
                y = draw_title(y, continued=True)
                y = ensure_space(y, line_height + cell_padding * 2 + 38)
                y = draw_section_label(y, "Summary Table", (0.19, 0.56, 0.25))
                y = draw_summary_header(y)

            if row_num % 2 == 0:
                p.setFillColorRGB(0.92, 0.97, 0.92)
            else:
                p.setFillColorRGB(0.98, 1.0, 0.98)
            p.rect(margin, y - rh + line_height, usable_width, rh, fill=1, stroke=0)

            p.setStrokeColorRGB(0.85, 0.85, 0.85)
            p.setLineWidth(0.3)
            p.line(margin, y - rh + line_height, margin + usable_width, y - rh + line_height)

            p.setFont("Helvetica", font_size)
            x = margin
            for idx, lines in enumerate(wrapped):
                ty = y
                if idx == 4 and float(item.get('lop_leaves', 0) or 0) > 0:
                    p.setFillColorRGB(0.8, 0, 0)
                else:
                    p.setFillColorRGB(0.1, 0.1, 0.1)
                for line in lines:
                    p.drawString(x + 4, ty, line)
                    ty -= line_height
                x += summary_col_widths[idx]

            y = y - rh - 1
            row_num += 1

        return y - 16

    # ── render ────────────────────────────────────────────────────────────────

    y = page_height - 30
    y = draw_title(y)
    y = draw_summary(y)
    y = ensure_space(y, line_height + cell_padding * 2 + 38)
    y = draw_section_label(y, "Detailed Leave Records", (0.16, 0.45, 0.72))
    y = draw_header(y, header_fill=(0.16, 0.45, 0.72))

    row_num = 0
    for leave in leaves:
        p_days, l_days = _get_leave_paid_lop(leave)
        rep_days = _get_report_days(leave)
        w_days = emp_working_days_map.get(
            getattr(leave, 'employee_id', None),
            max(0.0, _get_month_days_for_report([leave], leave.employee, from_date, to_date) - l_days)
        )
        row = [
            f"{leave.employee.employee_id} - {leave.employee.full_name}" if leave.employee else "N/A",
            _format_leave_type_display(leave),
            _format_days(p_days),
            _format_days(l_days),
            str(leave.start_date),
            str(leave.end_date),
            _format_days(rep_days),
            _format_days(w_days),
            (leave.status or '').title(),
            _format_bridge_pattern(leave),
            leave.reason or '',
            leave.admin_comment or '',
        ]

        rh, wrapped = row_height(row)

        # new page if row doesn't fit
        if y - rh < 30:
            p.showPage()
            y = page_height - 30
            y = draw_title(y, continued=True)
            y = ensure_space(y, line_height + cell_padding * 2 + 38)
            y = draw_section_label(y, "Detailed Leave Records", (0.16, 0.45, 0.72))
            y = draw_header(y)

        y = draw_row(y, row, row_num, wrapped, rh, even_fill=(0.92, 0.96, 1.0), odd_fill=(0.98, 0.99, 1.0))
        row_num += 1

    p.save()
    output.seek(0)
    return output.getvalue()


def parse_rate_card_amount(value):
    text = str(value or '').strip()
    if not text:
        return Decimal('0')

    normalized = text.replace(',', '')
    normalized = re.sub(r'[^0-9.\-]', '', normalized)
    if not normalized:
        return Decimal('0')

    try:
        return Decimal(normalized)
    except (InvalidOperation, ValueError):
        return Decimal('0')


def _format_money(value):
    try:
        amount = Decimal(str(value or 0))
    except (InvalidOperation, ValueError, TypeError):
        amount = Decimal('0')
    return f"{amount.quantize(Decimal('0.01'))}"


def _format_export_date(value):
    if not value:
        return '-'
    return value.strftime('%d-%b-%Y')


def _format_reporting_period(month=None, year=None, start_date=None, end_date=None):
    if start_date and end_date:
        return f"{_format_export_date(start_date)} to {_format_export_date(end_date)}"
    if month and year:
        return f"{calendar.month_name[int(month)]} {year}"
    return '-'


def export_company_employee_financials_xlsx(rows, company_name, month=None, year=None, start_date=None, end_date=None):
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = 'Employees'

    worksheet.append([f'Company: {company_name}'])
    worksheet.append([f'Reporting Period: {_format_reporting_period(month=month, year=year, start_date=start_date, end_date=end_date)}'])
    worksheet.append([])

    headers = [
        'S.No', 'Name', 'Date of Joining', 'Project Name',
        'Hourly Rate Card', 'Total Hours', 'Client Billable Amount', 'Pro Rated Gross',
        'PF Contributor', 'PF Adjustment', 'Margin'
    ]
    worksheet.append(headers)

    header_row_index = 4
    for cell in worksheet[header_row_index]:
        cell.font = Font(bold=True)

    total_margin = Decimal('0.00')
    for row in rows:
        pf_adjustment = Decimal(str(row.get('pf_adjustment', 0)))
        margin_value = Decimal(str(row['margin']))
        total_margin += margin_value
        worksheet.append([
            row['serial_number'],
            row['name'],
            _format_export_date(row['date_of_joining']),
            row['project_name'],
            float(Decimal(str(row.get('hourly_rate_card', 0)))),
            float(Decimal(str(row.get('total_hours', 0)))),
            float(Decimal(str(row.get('client_billable_amount', row['client_rate_card'])))),
            float(_row_pro_rated_gross(row)),
            row.get('pf_contributor', 'No'),
            float(pf_adjustment),
            float(margin_value),
        ])

    worksheet.append([])
    worksheet.append(['', '', '', '', '', '', '', '', '', 'Total Margin', float(total_margin)])
    total_row_index = worksheet.max_row
    worksheet[f'J{total_row_index}'].font = Font(bold=True)
    total_margin_color = 'FF0000' if total_margin < 0 else '008000' if total_margin > 0 else '000000'
    worksheet[f'K{total_row_index}'].font = Font(bold=True, color=total_margin_color)

    worksheet.column_dimensions['A'].width = 10
    worksheet.column_dimensions['B'].width = 28
    worksheet.column_dimensions['C'].width = 18
    worksheet.column_dimensions['D'].width = 28
    worksheet.column_dimensions['E'].width = 16
    worksheet.column_dimensions['F'].width = 12
    worksheet.column_dimensions['G'].width = 20
    worksheet.column_dimensions['H'].width = 16
    worksheet.column_dimensions['I'].width = 14
    worksheet.column_dimensions['J'].width = 16
    worksheet.column_dimensions['K'].width = 16

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return output.getvalue()


def export_company_employee_financials_pdf(rows, company_name, month=None, year=None, start_date=None, end_date=None):
    output = io.BytesIO()
    page_width, page_height = landscape(A4)
    pdf = canvas.Canvas(output, pagesize=landscape(A4))

    margin = 28
    usable_width = page_width - 2 * margin
    line_height = 11
    cell_padding = 5
    font_size = 8

    columns = [
        ('S.No', 0.05, 5),
        ('Name', 0.16, 18),
        ('Date of Joining', 0.11, 12),
        ('Project Name', 0.16, 18),
        ('Hourly Rate', 0.09, 10),
        ('Hours', 0.07, 6),
        ('Billable', 0.10, 12),
        ('Pro Rated Gross', 0.10, 12),
        ('PF Adj', 0.07, 10),
        ('Margin', 0.09, 12),
    ]

    col_widths = [usable_width * c[1] for c in columns]
    col_wraps = [c[2] for c in columns]
    col_labels = [c[0] for c in columns]

    def wrap_cell(text, max_chars):
        text = str(text) if text else ''
        return textwrap.wrap(text, width=max_chars, break_long_words=True, break_on_hyphens=False) or ['']

    def row_height(row_data):
        wrapped = [wrap_cell(row_data[i], col_wraps[i]) for i in range(len(col_widths))]
        line_count = max(len(item) for item in wrapped)
        return line_count * line_height + cell_padding * 2, wrapped

    def draw_title(y, continued=False):
        title = f"Employee Financial Report - {company_name}" + (" (continued)" if continued else "")
        pdf.setFont('Helvetica-Bold', 13)
        pdf.drawString(margin, y, title)
        pdf.setFont('Helvetica', 9)
        pdf.drawRightString(page_width - margin, y, _format_reporting_period(month=month, year=year, start_date=start_date, end_date=end_date))
        return y - 20

    def draw_header(y):
        header_h = line_height + cell_padding * 2
        pdf.setFillColorRGB(0.16, 0.45, 0.72)
        pdf.rect(margin, y - cell_padding, usable_width, header_h, fill=1, stroke=0)
        pdf.setFillColorRGB(1, 1, 1)
        pdf.setFont('Helvetica-Bold', font_size)
        x = margin
        for idx, label in enumerate(col_labels):
            pdf.drawString(x + 4, y + 2, label)
            x += col_widths[idx]
        pdf.setFillColorRGB(0, 0, 0)
        return y - header_h - 3

    def ensure_space(y, needed_space):
        if y - needed_space < 30:
            pdf.showPage()
            y = page_height - 30
            y = draw_title(y, continued=True)
            y = draw_header(y)
        return y

    def draw_row(y, row_data, index, wrapped, rh, margin_value):
        if index % 2 == 0:
            pdf.setFillColorRGB(0.95, 0.97, 1.0)
        else:
            pdf.setFillColorRGB(1, 1, 1)
        pdf.rect(margin, y - rh + line_height, usable_width, rh, fill=1, stroke=0)

        pdf.setFont('Helvetica', font_size)
        x = margin
        for idx, lines in enumerate(wrapped):
            if idx == len(wrapped) - 1:
                if margin_value < 0:
                    pdf.setFillColor(colors.red)
                elif margin_value > 0:
                    pdf.setFillColor(colors.green)
                else:
                    pdf.setFillColorRGB(0.1, 0.1, 0.1)
            else:
                pdf.setFillColorRGB(0.1, 0.1, 0.1)
            text_y = y
            for line in lines:
                pdf.drawString(x + 4, text_y, line)
                text_y -= line_height
            x += col_widths[idx]
        pdf.setFillColorRGB(0.1, 0.1, 0.1)
        return y - rh - 1

    def draw_total(y, total_margin):
        label_y = y - 8
        pdf.setStrokeColorRGB(0.75, 0.75, 0.75)
        pdf.line(margin, label_y + 8, page_width - margin, label_y + 8)
        pdf.setFont('Helvetica-Bold', 10)
        pdf.setFillColorRGB(0.1, 0.1, 0.1)
        pdf.drawRightString(page_width - margin - 85, label_y, 'Total Margin:')
        if total_margin < 0:
            pdf.setFillColor(colors.red)
        elif total_margin > 0:
            pdf.setFillColor(colors.green)
        else:
            pdf.setFillColorRGB(0.1, 0.1, 0.1)
        pdf.drawRightString(page_width - margin, label_y, _format_money(total_margin))
        pdf.setFillColorRGB(0.1, 0.1, 0.1)
        return label_y - 16

    y = page_height - 30
    y = draw_title(y)
    y = draw_header(y)
    total_margin_before_pf_adjustment = Decimal('0.00')
    total_pf_adjustment = Decimal('0.00')
    total_margin = Decimal('0.00')

    for index, row in enumerate(rows):
        margin_before_pf_adjustment = Decimal(str(row.get('margin_before_pf_adjustment', row['margin'])))
        pf_adjustment = Decimal(str(row.get('pf_adjustment', 0)))
        margin_value = Decimal(str(row['margin']))
        total_margin_before_pf_adjustment += margin_before_pf_adjustment
        total_pf_adjustment += pf_adjustment
        total_margin += margin_value
        row_data = [
            row['serial_number'],
            row['name'],
            _format_export_date(row['date_of_joining']),
            row['project_name'],
            _format_money(row.get('hourly_rate_card', 0)),
            _format_money(row.get('total_hours', 0)),
            _format_money(row.get('client_billable_amount', row['client_rate_card'])),
            _format_money(_row_pro_rated_gross(row)),
            _format_money(pf_adjustment),
            _format_money(margin_value),
        ]
        rh, wrapped = row_height(row_data)
        y = ensure_space(y, rh + 10)
        y = draw_row(y, row_data, index, wrapped, rh, margin_value)

    if rows:
        y = ensure_space(y, 24)
        y = draw_total(y, total_margin)
    else:
        pdf.setFont('Helvetica', 10)
        pdf.drawString(margin, y - 10, 'No employees found for the selected month.')

    pdf.save()
    output.seek(0)
    return output.getvalue()


def _safe_decimal(value):
    try:
        return Decimal(str(value or 0))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal('0')


def _row_pro_rated_gross(row):
    return _safe_decimal(row.get('pro_rated_gross', row.get('ctc_offered')))


def export_employee_selected_margin_xlsx(rows, employee_name):
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = 'Selected Margin Reports'

    worksheet.append([f'Employee: {employee_name}'])
    worksheet.append([f'Generated On: {datetime.now().strftime("%d-%b-%Y %H:%M")}'])
    worksheet.append([])

    headers = [
        'S.No', 'Month', 'Project Name', 'Hourly Rate Card', 'Total Hours',
        'Client Billable Amount', 'Pro Rated Gross', 'PF Contributor', 'PF Adjustment', 'Margin'
    ]
    worksheet.append(headers)
    for cell in worksheet[4]:
        cell.font = Font(bold=True)

    total_margin = Decimal('0.00')

    for row in rows:
        client_billable = _safe_decimal(row.get('client_billable_amount'))
        pro_rated_gross = _row_pro_rated_gross(row)
        margin_value = _safe_decimal(row.get('margin'))
        pf_adjustment = _safe_decimal(row.get('pf_adjustment'))

        total_margin += margin_value

        worksheet.append([
            row.get('serial_number', ''),
            row.get('month_label', '-'),
            row.get('project_name', '-'),
            float(_safe_decimal(row.get('hourly_rate_card'))),
            float(_safe_decimal(row.get('total_hours'))),
            float(client_billable),
            float(pro_rated_gross),
            row.get('pf_contributor', 'No'),
            float(pf_adjustment),
            float(margin_value),
        ])

    worksheet.append([])
    worksheet.append(['', '', '', '', '', '', '', '', 'Total Margin', float(total_margin)])
    total_row = worksheet.max_row
    worksheet[f'I{total_row}'].font = Font(bold=True)
    worksheet[f'J{total_row}'].font = Font(bold=True, color='FF0000' if total_margin < 0 else '008000')

    worksheet.column_dimensions['A'].width = 8
    worksheet.column_dimensions['B'].width = 18
    worksheet.column_dimensions['C'].width = 28
    worksheet.column_dimensions['D'].width = 16
    worksheet.column_dimensions['E'].width = 12
    worksheet.column_dimensions['F'].width = 22
    worksheet.column_dimensions['G'].width = 16
    worksheet.column_dimensions['H'].width = 14
    worksheet.column_dimensions['I'].width = 14
    worksheet.column_dimensions['J'].width = 14

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return output.getvalue()


def export_employee_selected_margin_pdf(rows, employee_name):
    output = io.BytesIO()
    page_width, page_height = landscape(A4)
    pdf = canvas.Canvas(output, pagesize=landscape(A4))

    margin = 28
    usable_width = page_width - (2 * margin)
    line_height = 11
    font_size = 8

    columns = [
        ('S.No', 0.05, 4),
        ('Month', 0.10, 10),
        ('Project Name', 0.19, 18),
        ('Hourly Rate', 0.09, 10),
        ('Hours', 0.07, 7),
        ('Billable', 0.13, 13),
        ('Pro Rated Gross', 0.11, 12),
        ('PF Adj', 0.09, 10),
        ('Margin', 0.10, 12),
    ]
    col_widths = [usable_width * c[1] for c in columns]
    col_wraps = [c[2] for c in columns]
    col_labels = [c[0] for c in columns]

    def wrap_cell(text, max_chars):
        text = str(text) if text is not None else ''
        return textwrap.wrap(text, width=max_chars, break_long_words=True, break_on_hyphens=False) or ['']

    def get_row_height(row_values):
        wrapped = [wrap_cell(row_values[i], col_wraps[i]) for i in range(len(row_values))]
        max_lines = max(len(item) for item in wrapped)
        return max_lines * line_height + 8, wrapped

    def draw_title(y, continued=False):
        heading = f'Selected Margin Reports - {employee_name}' + (' (continued)' if continued else '')
        pdf.setFont('Helvetica-Bold', 13)
        pdf.drawString(margin, y, heading)
        pdf.setFont('Helvetica', 9)
        pdf.drawRightString(page_width - margin, y, datetime.now().strftime('%d-%b-%Y %H:%M'))
        return y - 20

    def draw_header(y):
        pdf.setFillColorRGB(0.16, 0.45, 0.72)
        pdf.rect(margin, y - 2, usable_width, line_height + 8, fill=1, stroke=0)
        pdf.setFillColorRGB(1, 1, 1)
        pdf.setFont('Helvetica-Bold', font_size)
        x = margin
        for idx, label in enumerate(col_labels):
            pdf.drawString(x + 3, y + 1, label)
            x += col_widths[idx]
        pdf.setFillColorRGB(0.1, 0.1, 0.1)
        return y - (line_height + 10)

    def ensure_space(y, needed_space):
        if y - needed_space < 34:
            pdf.showPage()
            y = page_height - 30
            y = draw_title(y, continued=True)
            y = draw_header(y)
        return y

    y = page_height - 30
    y = draw_title(y)
    y = draw_header(y)

    total_margin = Decimal('0.00')

    for index, row in enumerate(rows):
        client_billable = _safe_decimal(row.get('client_billable_amount'))
        pro_rated_gross = _row_pro_rated_gross(row)
        margin_value = _safe_decimal(row.get('margin'))
        pf_adjustment = _safe_decimal(row.get('pf_adjustment'))

        total_margin += margin_value

        row_values = [
            row.get('serial_number', ''),
            row.get('month_label', '-'),
            row.get('project_name', '-'),
            _format_money(row.get('hourly_rate_card', 0)),
            _format_money(row.get('total_hours', 0)),
            _format_money(client_billable),
            _format_money(pro_rated_gross),
            _format_money(pf_adjustment),
            _format_money(margin_value),
        ]
        row_height, wrapped = get_row_height(row_values)
        y = ensure_space(y, row_height + 8)

        pdf.setFillColorRGB(0.95, 0.97, 1.0) if index % 2 == 0 else pdf.setFillColorRGB(1, 1, 1)
        pdf.rect(margin, y - row_height + 6, usable_width, row_height, fill=1, stroke=0)

        x = margin
        for col_idx, lines in enumerate(wrapped):
            if col_idx == len(wrapped) - 1:
                if margin_value < 0:
                    pdf.setFillColor(colors.red)
                elif margin_value > 0:
                    pdf.setFillColor(colors.green)
                else:
                    pdf.setFillColorRGB(0.1, 0.1, 0.1)
            else:
                pdf.setFillColorRGB(0.1, 0.1, 0.1)
            text_y = y
            for line in lines:
                pdf.setFont('Helvetica', font_size)
                pdf.drawString(x + 3, text_y, line)
                text_y -= line_height
            x += col_widths[col_idx]

        y -= row_height + 2

    y = ensure_space(y, 34)
    pdf.setStrokeColorRGB(0.75, 0.75, 0.75)
    pdf.line(margin, y, page_width - margin, y)
    y -= 14

    pdf.setFont('Helvetica-Bold', 10)
    pdf.setFillColorRGB(0.1, 0.1, 0.1)
    pdf.drawRightString(page_width - margin - 90, y, 'Total Margin:')
    if total_margin < 0:
        pdf.setFillColor(colors.red)
    elif total_margin > 0:
        pdf.setFillColor(colors.green)
    else:
        pdf.setFillColorRGB(0.1, 0.1, 0.1)
    pdf.drawRightString(page_width - margin, y, _format_money(total_margin))

    pdf.save()
    output.seek(0)
    return output.getvalue()
