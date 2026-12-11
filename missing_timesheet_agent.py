# -*- coding: utf-8 -*-
"""
missing_timesheet_agent.py
--------------------------
Detects employees who have missing timesheet entries for the previous
working week (Mon-Fri, excluding weekends and public holidays), and either
prints drafted reminder emails (--dry-run) or sends them via SMTP.

Usage:
  python missing_timesheet_agent.py                          # previous week, send emails
  python missing_timesheet_agent.py --dry-run                # previous week, print only
  python missing_timesheet_agent.py --week-start 2026-08-18  # specific week
  python missing_timesheet_agent.py --week-start 2026-08-18 --dry-run
"""

import argparse
import configparser
import os
import smtplib
import sys
from datetime import date, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pymysql

# ----------------------------------------------------------
# Config file (in the main project folder)
# ----------------------------------------------------------
CONFIG_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "timesheet_config.ini"))


def load_config() -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    if not os.path.exists(CONFIG_FILE):
        print(f"[ERROR] Config file not found: {CONFIG_FILE}")
        sys.exit(1)
    cfg.read(CONFIG_FILE)
    return cfg
# ----------------------------------------------------------
# Database connection (fetched from mcp_emp_portal.py)
# We mock the 'mcp' library so the agent can import just the
# DB credentials without needing the MCP server installed.
# ----------------------------------------------------------
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from unittest.mock import MagicMock
for _mod in ['mcp', 'mcp.server', 'mcp.server.fastmcp', 'mcp.server.mcpserver']:
    if _mod not in sys.modules:
        sys.modules[_mod] = MagicMock()

from mcp_emp_portal import EMP_DB_CONFIG
import pymysql

def get_db_connection():
    return pymysql.connect(**EMP_DB_CONFIG)


# ----------------------------------------------------------
# Date helpers
# ----------------------------------------------------------

def get_previous_week_start() -> date:
    """Return last Monday's date (the full week behind today)."""
    today = date.today()
    last_monday = today - timedelta(days=today.weekday() + 7)
    return last_monday


def get_working_days(start_date: date, end_date: date) -> list:
    """Return all Mon-Fri between start_date and end_date (inclusive)."""
    days = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:  # Mon-Fri
            days.append(current)
        current += timedelta(days=1)
    return days


# ----------------------------------------------------------
# DB queries
# ----------------------------------------------------------

def fetch_holidays_for_dates(dates: list) -> set:
    """
    Queries employees_holiday for mandatory holidays (is_optional=0)
    that fall within the given date list.
    """
    if not dates:
        return set()

    months_years = set((d.month, d.year) for d in dates)
    holiday_set = set()

    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            for month, year in months_years:
                cur.execute(
                    """
                    SELECT date
                    FROM employees_holiday
                    WHERE is_optional = 0
                      AND MONTH(date) = %s
                      AND YEAR(date) = %s
                    """,
                    (month, year),
                )
                for row in cur.fetchall():
                    holiday_set.add(row["date"])
    finally:
        conn.close()

    return holiday_set


def fetch_active_employees(week_start: date, week_end: date) -> list:
    """
    Returns active employees who should be filing timesheets.
    Excludes:
      - is_internal = True
      - employee_id LIKE 'CONS-%'
      - Employees not yet joined or already relieved during the week
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id              AS employee_db_id,
                    employee_id,
                    first_name,
                    last_name,
                    email,
                    date_of_joining,
                    relieving_date
                FROM employees_employee
                WHERE is_active   = 1
                  AND status = 'active'
                  AND is_internal = 0
                  AND requires_timesheet = 1
                  AND (employee_id IS NULL OR employee_id NOT LIKE 'CONS-%%')
                  AND date_of_joining <= %s
                  AND (relieving_date IS NULL OR relieving_date >= %s)
                ORDER BY employee_id
                """,
                (week_end, week_end),
            )
            return cur.fetchall()
    finally:
        conn.close()


def fetch_submitted_dates(employee_db_ids: list, week_start: date, week_end: date) -> dict:
    """
    Returns {employee_db_id: set(dates)} for all timesheet entries in the week.
    Any row present counts as a submitted day.
    """
    if not employee_db_ids:
        return {}

    placeholders = ", ".join(["%s"] * len(employee_db_ids))
    conn = get_db_connection()
    result = {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT employee_id, date
                FROM employees_timesheet
                WHERE employee_id IN ({placeholders})
                  AND date >= %s
                  AND date <= %s
                """,
                (*employee_db_ids, week_start, week_end),
            )
            for row in cur.fetchall():
                emp_id = row["employee_id"]
                d = row["date"]
                if isinstance(d, str):
                    d = date.fromisoformat(d)
                result.setdefault(emp_id, set()).add(d)
    finally:
        conn.close()

    return result


# ----------------------------------------------------------
# Email helpers
# ----------------------------------------------------------

def format_missing_weeks(missing_dates: list) -> str:
    """Group missing dates into Mon-Sun blocks (weeks) and return a formatted string."""
    weeks = set()
    for d in missing_dates:
        # Find the Monday of the week for this date
        monday = d - timedelta(days=d.weekday())
        sunday = monday + timedelta(days=6)
        weeks.add((monday, sunday))
        
    sorted_weeks = sorted(list(weeks))
    
    # Check if all missing weeks are strictly consecutive
    is_consecutive = True
    if len(sorted_weeks) > 1:
        for i in range(1, len(sorted_weeks)):
            if sorted_weeks[i][0] != sorted_weeks[i-1][0] + timedelta(days=7):
                is_consecutive = False
                break
                
    if is_consecutive and len(sorted_weeks) > 1:
        m = sorted_weeks[0][0]
        s = sorted_weeks[-1][1]
        m_str = f"{m.day}{'th' if 11<=m.day<=13 else {1:'st',2:'nd',3:'rd'}.get(m.day%10,'th')} {m.strftime('%b %Y')}"
        s_str = f"{s.day}{'th' if 11<=s.day<=13 else {1:'st',2:'nd',3:'rd'}.get(s.day%10,'th')} {s.strftime('%b %Y')}"
        return f"  - From the week of {m_str} continuously up to {s_str}"
        
    lines = []
    for m, s in sorted_weeks:
        m_str = f"{m.day}{'th' if 11<=m.day<=13 else {1:'st',2:'nd',3:'rd'}.get(m.day%10,'th')} {m.strftime('%b %Y')}"
        s_str = f"{s.day}{'th' if 11<=s.day<=13 else {1:'st',2:'nd',3:'rd'}.get(s.day%10,'th')} {s.strftime('%b %Y')}"
        lines.append(f"  - Week of {m_str} to {s_str}")
        
    return "\n".join(lines)


def draft_email(employee: dict, missing_dates: list, end_date: date) -> dict:
    """Build the email subject and body for one employee."""
    name   = f"{employee['first_name']} {employee['last_name']}"
    emp_id = employee.get("employee_id") or f"DB-{employee['employee_db_id']}"

    missing_weeks_str = format_missing_weeks(missing_dates)

    subject = f"Timesheet Missing - {name} ({emp_id})"
    body = (
        f"Dear {name},\n\n"
        f"This is a gentle reminder that your timesheets are missing for the following weeks:\n\n"
        f"{missing_weeks_str}\n\n"
        f"Please update your timesheets at your earliest convenience.\n\n"
        f"Regards,\n"
        f"HR / Payroll Team\n"
    )
    return {
        "to":           employee.get("email") or "",
        "subject":      subject,
        "body":         body,
        "name":         name,
        "emp_id":       emp_id,
        "missing_weeks": missing_weeks_str.strip(),
    }


def send_email(smtp: dict, to: list, cc: list, subject: str, body: str) -> bool:
    """Send an email via SMTP. Returns True on success."""
    if not to:
        return False
    msg = MIMEMultipart("alternative")
    msg["From"]    = smtp["from"]
    msg["To"]      = ", ".join(to)
    if cc:
        msg["Cc"]  = ", ".join(cc)
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    all_recipients = to + cc
    try:
        with smtplib.SMTP(smtp["host"], int(smtp["port"])) as server:
            server.ehlo()
            server.starttls()
            # Skip login for relay mode (no credentials needed)
            if smtp.get("user", "").strip() and smtp.get("password", "").strip():
                server.login(smtp["user"], smtp["password"])
            server.sendmail(smtp["from"], all_recipients, msg.as_string())
        return True
    except Exception as exc:
        print(f"  [ERROR] Failed to send to {all_recipients}: {exc}")
        return False


# ----------------------------------------------------------
# Main agent logic
# ----------------------------------------------------------

def run(week_start: date, dry_run: bool):
    cfg = load_config()
    
    # ----------------------------------------------------------
    # SMTP Hardcoded (matching Django project settings)
    # ----------------------------------------------------------
    smtp = {
        "host": "smtp-relay.gmail.com",
        "port": 587,
        "user": "",
        "password": "",
        "from": "no-reply@mlopssol.com"
    }

    hr_emails = [e.strip() for e in cfg.get("Timesheet", "hr_emails",  fallback="").split(",") if e.strip()]
    concerned_persons = [e.strip() for e in cfg.get("Timesheet", "concerned_persons", fallback="").split(",") if e.strip()]
    summary_to = [e.strip() for e in cfg.get("Timesheet", "summary_to", fallback="").split(",") if e.strip()]

    week_end = week_start + timedelta(days=4)  # Friday

    print("")
    print("=" * 60)
    print("  Missing Timesheet Agent")
    print(f"  Week : {week_start.strftime('%d %b %Y')} (Mon) to {week_end.strftime('%d %b %Y')} (Fri)")
    print(f"  HR Emails        : {hr_emails or '(none)'}")
    print(f"  Concerned Persons: {concerned_persons or '(none)'}")
    print(f"  Mode   : {'DRY RUN - no emails sent' if dry_run else 'LIVE - emails will be sent'}")
    print("=" * 60)
    print("")

    global_start = date(2026, 1, 1)
    
    # Step 1 - Working days = Mon-Fri minus holidays from Jan 1 2026 to week_end
    all_days     = get_working_days(global_start, week_end)
    holidays     = fetch_holidays_for_dates(all_days)
    working_days = [d for d in all_days if d not in holidays]

    if not working_days:
        print("No working days found in the range. Nothing to do.")
        return

    # Step 2 - Active employees who require timesheets
    employees = fetch_active_employees(week_start, week_end)
    print(f"Active employees to check: {len(employees)}")
    print("")

    if not employees:
        print("No employees found matching criteria.")
        return

    # Step 3 - Fetch submitted timesheet dates for the entire period
    emp_db_ids    = [e["employee_db_id"] for e in employees]
    submitted_map = fetch_submitted_dates(emp_db_ids, global_start, week_end)

    # Step 4 - Find missing dates, draft/send emails
    missing_count = 0
    sent_count    = 0
    all_missing   = []

    for emp in employees:
        db_id   = emp["employee_db_id"]
        joining = emp["date_of_joining"]
        if isinstance(joining, str):
            joining = date.fromisoformat(joining)
            
        # Cap joining date to Jan 1, 2026 as per requirement
        if joining < date(2026, 1, 1):
            joining = date(2026, 1, 1)

        required  = [d for d in working_days if d >= joining]
        submitted = submitted_map.get(db_id, set())
        missing   = [d for d in required if d not in submitted]

        if not missing:
            continue

        missing_count += 1
        week_sunday = week_start + timedelta(days=6)
        draft = draft_email(emp, missing, week_sunday)
        all_missing.append(draft)

        # Determine TO / CC based on config
        to_list = []
        cc_list = []

        if draft["to"]:
            to_list.append(draft["to"])
        
        if hr_emails:
            cc_list.extend(hr_emails)
            
        if concerned_persons:
            cc_list.extend(concerned_persons)
            
        # Remove duplicates from CC
        cc_list = list(dict.fromkeys(cc_list))

        if dry_run:
            print("-" * 55)
            print(f"TO      : {to_list or '(no recipient)'}")
            print(f"CC      : {cc_list or '(none)'}")
            print(f"SUBJECT : {draft['subject']}")
            print(f"BODY    :\n{draft['body']}")
        else:
            if not to_list:
                print(f"  [SKIP] {draft['name']} ({draft['emp_id']}) - no recipient resolved.")
                continue
            print(f"  Sending to {to_list} CC {cc_list} ...", end=" ")
            ok = send_email(smtp, to_list, cc_list, draft["subject"], draft["body"])
            if ok:
                sent_count += 1
                print("OK")

    # Consolidated summary email
    if summary_to and all_missing:
        summary_subject = (
            f"[Timesheet Summary] {missing_count} employee(s) missing "
            f"for week of {week_start.strftime('%d %b %Y')}"
        )
        lines = [f"Missing timesheet report - from {week_start} to {week_end}\n"]
        for d in all_missing:
            lines.append(f"\n  - {d['name']} ({d['emp_id']}): missing weeks:\n    {d['missing_weeks'].replace('  - ', '- ')}")
        summary_body = "\n".join(lines)

        if dry_run:
            print("")
            print("-" * 55)
            print(f"SUMMARY EMAIL -> {summary_to}")
            print(summary_body)
        else:
            print(f"\n  Sending summary to {summary_to} ...", end=" ")
            ok = send_email(smtp, summary_to, [], summary_subject, summary_body)
            print("OK" if ok else "FAILED")

    print("")
    print("=" * 60)
    print(f"  Total with missing timesheets : {missing_count}")
    if not dry_run:
        print(f"  Emails sent                   : {sent_count}")
    print("=" * 60)
    print("")


# ----------------------------------------------------------
# Entry point
# ----------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Missing Timesheet Reminder Agent")
    parser.add_argument(
        "--week-start",
        type=str,
        default=None,
        help="ISO date (YYYY-MM-DD) of the Monday to check. Defaults to previous week.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Print emails to console instead of sending.",
    )
    args = parser.parse_args()

    if args.week_start:
        try:
            ws = date.fromisoformat(args.week_start)
            if ws.weekday() != 0:
                print(f"[ERROR] --week-start must be a Monday. Got: {ws.strftime('%A %d %b %Y')}")
                sys.exit(1)
        except ValueError:
            print(f"[ERROR] Invalid date format: {args.week_start}. Use YYYY-MM-DD.")
            sys.exit(1)
    else:
        ws = get_previous_week_start()

    run(week_start=ws, dry_run=args.dry_run)
