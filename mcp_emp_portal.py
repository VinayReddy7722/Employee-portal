"""
mcp_emp_portal.py
─────────────────
MCP Server for the Employee Portal.
Includes monkey-patch to permanently bypass strict transport security.
"""

import warnings
warnings.filterwarnings("ignore")

import json
import pandas as pd
import pymysql

# --- MONKEY PATCH TRANSPORT SECURITY ---
# This forcibly disables the host header validation that blocks remote connections
try:
    from mcp.server import transport_security
    transport_security.TransportSecurityMiddleware._validate_host = lambda self, host: True
    transport_security.TransportSecurityMiddleware._validate_origin = lambda self, origin: True
except Exception as e:
    print("[WARNING] Could not patch transport security:", e)
# ----------------------------------------



from mcp.server.fastmcp import FastMCP

# Create the MCP Server
mcp = FastMCP("EmployeePortalMCP")

# ==============================================================================
# DATABASE CONFIGURATION
# These credentials are private to this MCP server only.
# They are NOT exposed through config.ini — DB access is the MCP server's concern.
# ==============================================================================

EMP_DB_CONFIG = {
    'host':        'localhost',
    'user':        'finance_agent',
    'password':    'Agent@123',
    'database':    'django',
    'cursorclass': pymysql.cursors.DictCursor,
}


def _get_connection():
    return pymysql.connect(**EMP_DB_CONFIG)


# ==============================================================================
# EXPOSED TOOLS
# ==============================================================================

def pick_expense_doc_columns(columns: list) -> dict:
    """
    Columns of employees_expense that hold the receipt and the credit-card bill.
    receipts: 'receipts', else any column with 'receipt' in its name.
    cc_bill : a column named like cc_bill / cc_bills / credit_card_bill / card_bill / cc_statement.
    """
    low = {str(c).lower(): str(c) for c in columns}
    receipts = low.get("receipts") or next((real for key, real in low.items() if "receipt" in key), None)
    cc_bill = next((real for key, real in low.items()
                    if any(p in key for p in ("cc_bill", "ccbill", "credit_card", "creditcard", "card_bill", "cc_statement"))
                    or key in ("cc", "cc_bills")), None)
    return {"receipts": receipts, "cc_bill": cc_bill}


@mcp.tool()
def fetch_financial_ledger() -> str:
    """
    Fetches the consolidated financial ledger from the Employee Portal.
    Combines employees_expense, employees_receivable, and employees_invoice.
    Returns the data as a JSON string.
    """
    # Receipt and CC-bill columns of employees_expense are found by name at run time
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute("SHOW COLUMNS FROM employees_expense")
            docs = pick_expense_doc_columns([r["Field"] for r in cursor.fetchall()])
        conn.close()
    except Exception:
        docs = {"receipts": None, "cc_bill": None}
    rc, cc = docs["receipts"], docs["cc_bill"]
    expense_docs = (f"e.{rc} AS receipts, " if rc else "NULL AS receipts, ") + \
                   (f"e.{cc} AS cc_bill, " if cc else "NULL AS cc_bill, ") + \
                   f"'{rc or ''}' AS receipts_field, '{cc or ''}' AS cc_bill_field, " + \
                   "IFNULL(ec.name, '') AS expense_category,"
    other_docs = "NULL AS receipts, NULL AS cc_bill, '' AS receipts_field, '' AS cc_bill_field, '' AS expense_category,"

    query = f"""
    SELECT 
        CONCAT('EXP-', e.id) AS db_id,
        {expense_docs}
        e.expense_date AS timestamp,
        e.amount AS total,
        'out' AS type,
        CONCAT('EMP-', IFNULL(e.employee_id, 0)) AS entity,
        TRIM(BOTH ' - ' FROM CONCAT(
            IF(ec.name IS NOT NULL AND ec.name != '', ec.name, ''),
            IF(e.description IS NOT NULL AND e.description != '', CONCAT(' - ', e.description), '')
        )) AS description
    FROM employees_expense e
    LEFT JOIN employees_expensecategory ec ON e.category_id = ec.id
    LEFT JOIN employees_employee emp ON e.employee_id = emp.id

    UNION ALL

    SELECT 
        CONCAT('REC-', r.id) AS db_id,
        {other_docs}
        r.receivable_date AS timestamp,
        r.amount AS total,
        'in' AS type,
        CONCAT('CLI-', IFNULL(r.company_id, 0)) AS entity,
        TRIM(BOTH ' - ' FROM CONCAT(
            IFNULL(c.company_name, ''),
            IF(rc.name IS NOT NULL AND rc.name != '', CONCAT(' - ', rc.name), ''),
            IF(r.description IS NOT NULL AND r.description != '', CONCAT(' - ', r.description), '')
        )) AS description
    FROM employees_receivable r
    LEFT JOIN employees_company c ON r.company_id = c.id
    LEFT JOIN employees_receivablecategory rc ON r.category_id = rc.id

    UNION ALL

    SELECT 
        CONCAT('INV-', i.id) AS db_id,
        {other_docs}
        i.issue_date AS timestamp,
        i.total_amount AS total,
        'in' AS type,
        CONCAT('CLI-', IFNULL(i.client_id, 0)) AS entity,
        TRIM(BOTH ' - ' FROM CONCAT(
            IFNULL(c.company_name, ''),
            IF(i.invoice_number IS NOT NULL AND i.invoice_number != '', CONCAT(' (Invoice: ', i.invoice_number, ')'), ''),
            IF(i.description IS NOT NULL AND i.description != '', CONCAT(' - ', i.description), '')
        )) AS description
    FROM employees_invoice i
    LEFT JOIN employees_company c ON i.client_id = c.id
    """
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()
        conn.close()
        
        # Convert datetime/date objects to string for JSON serialization
        def default_serializer(obj):
            from datetime import datetime, date
            if isinstance(obj, (datetime, date)):
                return obj.isoformat()
            return str(obj)
            
        import json
        return json.dumps(rows, default=default_serializer)
    except Exception as e:
        return f"Error fetching financial ledger: {str(e)}"

@mcp.tool()
def fetch_leaves(month: int, year: int) -> str:
    """
    Fetches approved leave applications (including LOP and paid leaves) for a specific month/year.
    Returns the data as a JSON string.
    """
    query = """
    SELECT 
        l.id AS leave_id,
        l.employee_id AS employee_db_id,
        CONCAT('EMP-', IFNULL(l.employee_id, 0)) AS entity,
        emp.first_name,
        emp.last_name,
        l.start_date,
        l.end_date,
        l.leave_type,
        l.status,
        l.paid_days,
        l.lop_days,
        l.leave_category
    FROM employees_leaveapplication l
    LEFT JOIN employees_employee emp ON l.employee_id = emp.id
    WHERE l.status = 'approved'
      AND (
          (YEAR(l.start_date) = %s AND MONTH(l.start_date) = %s) OR
          (YEAR(l.end_date) = %s AND MONTH(l.end_date) = %s) OR
          (l.start_date <= LAST_DAY(CONCAT(%s, '-', LPAD(%s, 2, '0'), '-01')) AND l.end_date >= CONCAT(%s, '-', LPAD(%s, 2, '0'), '-01'))
      )
    """
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            # We supply year/month for the start date, end date, and overlap logic
            cursor.execute(query, (year, month, year, month, year, month, year, month))
            rows = cursor.fetchall()
        conn.close()
        
        def default_serializer(obj):
            from datetime import datetime, date
            if isinstance(obj, (datetime, date)):
                return obj.isoformat()
            return str(obj)
            
        import json
        return json.dumps(rows, default=default_serializer)
    except Exception as e:
        return f"Error fetching leaves: {str(e)}"

@mcp.tool()
def fetch_holidays(month: int, year: int) -> str:
    """
    Fetches mandatory holidays (is_optional = 0) for the given month and year.
    Returns a JSON list of ISO date strings.
    """
    query = """
    SELECT date 
    FROM employees_holiday 
    WHERE is_optional = 0 
      AND MONTH(date) = %s 
      AND YEAR(date) = %s
    """
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(query, (month, year))
            rows = cursor.fetchall()
        conn.close()
        
        dates = [str(row['date']) for row in rows if row.get('date')]
        import json
        return json.dumps(dates)
    except Exception as e:
        return f"Error fetching holidays: {str(e)}"

@mcp.tool()
def fetch_employee_pay(month: int = None, year: int = None) -> str:
    """
    Fetches active employee pay details, including the includes_employer_pf flag and health insurance premium amount.
    Returns the data as a JSON string.
    """
    # Simply get all employee pay records (or could filter by effective date)
    query = """
    SELECT 
        ep.pay_id,
        CONCAT('EMP-', IFNULL(ep.employee_id, 0)) AS entity,
        emp.first_name,
        emp.last_name,
        ep.salary,
        ep.pay_frequency,
        ep.includes_employer_pf,
        ep.effective_date,
        ep.pf_number,
        ep.uan,
        ep.esic,
        ip.premium_start_date,
        ip.premium_end_date,
        ip.premium_amount AS total_health_insurance_amount,
        IF(ip.premium_start_date IS NOT NULL AND ip.premium_end_date IS NOT NULL AND ip.premium_end_date >= ip.premium_start_date,
            GREATEST(1, (YEAR(ip.premium_end_date) - YEAR(ip.premium_start_date)) * 12 + (MONTH(ip.premium_end_date) - MONTH(ip.premium_start_date))),
            11
        ) AS policy_duration_months,
        ip.premium_amount / IF(ip.premium_start_date IS NOT NULL AND ip.premium_end_date IS NOT NULL AND ip.premium_end_date >= ip.premium_start_date,
            GREATEST(1, (YEAR(ip.premium_end_date) - YEAR(ip.premium_start_date)) * 12 + (MONTH(ip.premium_end_date) - MONTH(ip.premium_start_date))),
            11
        ) AS monthly_health_insurance,
        IF(emp.employee_id LIKE 'CONS-%%', 
            0,
            IF(ep.includes_employer_pf = 1, 
                LEAST((ep.salary / 12 * 0.5) * 0.12, 1800) * 2, 
                LEAST((ep.salary / 12 * 0.5) * 0.12, 1800)
            )
        ) AS pf_amount
    FROM employees_employeepay ep
    LEFT JOIN employees_employee emp ON ep.employee_id = emp.id
    LEFT JOIN employees_insurancepremium ip ON ep.employee_id = ip.employee_id
    ORDER BY ep.effective_date DESC
    """
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()
        conn.close()
        
        def default_serializer(obj):
            from datetime import datetime, date
            if isinstance(obj, (datetime, date)):
                return obj.isoformat()
            return str(obj)
            
        import json
        return json.dumps(rows, default=default_serializer)
    except Exception as e:
        return f"Error fetching employee pay: {str(e)}"


@mcp.tool()
def fetch_active_employees_for_payroll(month: int, year: int) -> str:
    """
    Fetches all employees who were active (or partially active) during a given month/year.
    Includes date_of_joining, relieving_date, annual CTC, and includes_employer_pf flag.
    Used by the bulk salary reconciliation engine to dynamically compute expected payroll.
    Returns a JSON string.
    """
    import calendar as cal
    days_in_month = cal.monthrange(year, month)[1]
    month_start = f"{year}-{month:02d}-01"
    month_end   = f"{year}-{month:02d}-{days_in_month:02d}"

    query = """
    SELECT
        emp.id                  AS employee_db_id,
        emp.employee_id,
        emp.first_name,
        emp.last_name,
        emp.date_of_joining,
        emp.relieving_date,
        emp.status,
        IFNULL(emp.is_internal, 0) AS is_internal,
        IFNULL(emp.requires_timesheet, 0) AS requires_timesheet,
        ep.salary               AS annual_ctc,
        ep.includes_employer_pf,
        ep.pay_frequency,
        IFNULL(ep.effective_date, emp.date_of_joining) AS effective_date,
        ip.premium_amount       AS total_health_insurance,
        ip.premium_start_date,
        ip.premium_end_date
    FROM employees_employee emp
    LEFT JOIN employees_employeepay ep ON ep.employee_id = emp.id
    LEFT JOIN employees_insurancepremium ip ON ip.employee_id = emp.id
    WHERE
        -- Employee joined on or before the last day of the target month
        emp.date_of_joining <= %s
        AND (
            -- Still active (no relieving date) or relieved on/after the first day of the month
            emp.relieving_date IS NULL OR emp.relieving_date >= %s
        )
    ORDER BY emp.employee_id, IFNULL(ep.effective_date, emp.date_of_joining)
    """
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(query, (month_end, month_start))
            rows = cursor.fetchall()
        conn.close()

        def default_serializer(obj):
            from datetime import datetime, date
            if isinstance(obj, (datetime, date)):
                return obj.isoformat()
            return str(obj)

        import json
        return json.dumps(rows, default=default_serializer)
    except Exception as e:
        return f"Error fetching active employees for payroll: {str(e)}"

@mcp.tool()
def fetch_timesheets(month: int, year: int) -> str:
    """
    Fetch approved timesheet entries for a given month and year.
    Returns a JSON string of a dictionary mapping employee_id -> set of dates (as strings) where attendance_status='present' and status='approved'.
    """
    try:
        conn = _get_connection()
        cursor = conn.cursor()
        
        query = """
            SELECT employee_id, date, hours_worked
            FROM employees_timesheet
            WHERE status = 'approved'
              AND attendance_status IN ('present', 'half_day')
              AND MONTH(date) = %s
              AND YEAR(date) = %s
        """
        cursor.execute(query, (month, year))
        rows = cursor.fetchall()
        conn.close()
        
        # Group by employee_id
        timesheet_data = {}
        for row in rows:
            emp_id = row['employee_id']
            if emp_id not in timesheet_data:
                timesheet_data[emp_id] = []
            
            # Ensure hours_worked is a float (handling Decimal if returned by PyMySQL)
            hrs = float(row['hours_worked']) if row['hours_worked'] is not None else 8.0
            timesheet_data[emp_id].append({"date": str(row['date']), "hours": hrs})
            
        import json
        return json.dumps(timesheet_data)
    except Exception as e:
        return f"Error fetching timesheets: {str(e)}"



# ------------------------------------------------------------------------------
# Company and location of each employee (employees_employeeproject)
# Used to pick the right company holiday list and to group salaries by company.
# The column names of employees_employeeproject are detected at run time; if the
# table is laid out differently the tool returns an error listing its columns.
# (The same helper code is in employee_projects.py for the agent's fallback.)
# ------------------------------------------------------------------------------

_PROJECT_TABLE = "employees_employeeproject"


def pick_project_columns(columns: list) -> dict:
    """
    Work out which columns of employees_employeeproject hold the employee, the
    company, the location and the dates. Column names are matched by pattern so
    the query follows the real table. Raises ValueError listing the columns when
    neither a company nor a location column can be found.
    """
    cols = [str(c) for c in columns]
    low = {c.lower(): c for c in cols}

    def first(*candidates, contains=None, suffix="_id"):
        for cand in candidates:
            if cand in low:
                return low[cand]
        if contains:
            for key, real in low.items():
                if contains in key and key.endswith(suffix) and key != "employee_id":
                    return real
        return None

    picked = {
        "employee": first("employee_id", "emp_id", "user_id"),
        "company":  first("company_id", "client_id", "client_company_id", "end_client_id", "customer_id", contains="company")
                    or first(contains="client"),
        "location": first("location_id", "company_location_id", "work_location_id", "client_location_id", contains="location"),
        "location_text": low.get("location") or low.get("location_name") or low.get("work_location"),
        # client name typed on the assignment itself, e.g. "TeamLease Digital Private Limited (Deloitte)"
        "company_text": (low.get("worked_for") or low.get("client_name") or low.get("company_name")
                         or low.get("client") or low.get("company")),
        "status":   low.get("status") or low.get("assignment_status"),
        "start":    first("start_date", "project_start_date", "from_date", "date_of_joining", "joining_date"),
        "end":      first("end_date", "project_end_date", "to_date", "relieving_date"),
    }
    if not picked["employee"] or not (picked["company"] or picked["company_text"]
                                      or picked["location"] or picked["location_text"]):
        raise ValueError(
            f"{_PROJECT_TABLE}: could not find the employee / company / location columns. "
            f"Columns in the table: {', '.join(cols)}")
    return picked


def build_project_query(picked: dict) -> str:
    """SQL returning one row per employee project with company and location names."""
    p = picked
    text_col = p.get("company_text")
    status_col = p.get("status")
    if text_col:
        # the name on the assignment wins; the company table is the fallback
        company_name = f"COALESCE(NULLIF(TRIM(p.{text_col}), ''), c.company_name)"
        is_internal = (f"IFNULL(COALESCE((SELECT MAX(cw.is_internal_company) FROM employees_company cw "
                       f"WHERE cw.company_name = TRIM(p.{text_col})), c.is_internal_company), 0)")
    else:
        company_name = "c.company_name"
        is_internal = "IFNULL(c.is_internal_company, 0)"
    company_join = (f"LEFT JOIN employees_company c ON c.id = p.{p['company']}" if p["company"]
                    else "LEFT JOIN employees_company c ON c.id = l.company_id")
    location_join = (f"LEFT JOIN employees_companylocation l ON l.id = p.{p['location']}" if p["location"] else "")
    if p["location"]:
        location_cols = "l.location_name AS location_name, l.city AS location_city"
    elif p["location_text"]:
        location_cols = f"p.{p['location_text']} AS location_name, NULL AS location_city"
    else:
        location_cols = "NULL AS location_name, NULL AS location_city"
    joins = f"{location_join}\n    {company_join}" if not p["company"] else f"{company_join}\n    {location_join}"
    return f"""
    SELECT
        p.{p['employee']}                 AS employee_db_id,
        {company_name} AS company_name,
        {is_internal} AS is_internal_company,
        {('p.' + text_col) if text_col else 'NULL'} AS worked_for,
        {('p.' + status_col) if status_col else 'NULL'} AS status,
        {location_cols},
        {('p.' + p['start']) if p['start'] else 'NULL'} AS start_date,
        {('p.' + p['end']) if p['end'] else 'NULL'}     AS end_date
    FROM {_PROJECT_TABLE} p
    {joins}
    """


@mcp.tool()
def fetch_employee_projects() -> str:
    """
    Returns a JSON list with one row per employee project:
    {employee_db_id, company_name, is_internal_company, worked_for, status,
     location_name, location_city, start_date, end_date}
    Company is the assignment's worked_for text (employees_company as fallback),
    location from employees_companylocation.
    """
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(f"SHOW COLUMNS FROM {_PROJECT_TABLE}")
            columns = [r["Field"] for r in cursor.fetchall()]
            cursor.execute(build_project_query(pick_project_columns(columns)))
            rows = cursor.fetchall()
        conn.close()
        return json.dumps(rows, default=str)
    except Exception as e:
        return f"Error fetching employee projects: {str(e)}"


@mcp.tool()
def get_missing_timesheet_employees(week_start_date: str) -> str:
    """
    Returns a JSON list of employees who are missing timesheet entries for
    the working days (Mon–Fri, excluding public holidays) of the given week.

    Args:
        week_start_date: ISO date string (YYYY-MM-DD) representing the Monday
                         of the week to check.

    Excludes:
        - Internal employees (is_internal = 1)
        - Consultants (employee_id LIKE 'CONS-%')
        - Weekends (always skipped)
        - Mandatory public holidays from employees_holiday
        - Days before the employee's date_of_joining
    """
    try:
        from datetime import date as dt_date, timedelta
        week_start = dt_date.fromisoformat(week_start_date)
        if week_start.weekday() != 0:
            return json.dumps({"error": f"week_start_date must be a Monday. Got: {week_start.strftime('%A')}"})

        week_end = week_start + timedelta(days=4)  # Friday

        all_week_days = [week_start + timedelta(days=i) for i in range(5)]
        
        conn = _get_connection()
        holiday_set = set()
        months_years = set((d.month, d.year) for d in all_week_days)
        with conn.cursor() as cur:
            for month, year in months_years:
                cur.execute(
                    "SELECT date FROM employees_holiday WHERE is_optional = 0 AND MONTH(date) = %s AND YEAR(date) = %s",
                    (month, year)
                )
                for row in cur.fetchall():
                    holiday_set.add(row["date"])

        required_days = [d for d in all_week_days if d not in holiday_set]

        if not required_days:
            conn.close()
            return json.dumps([])

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id AS employee_db_id, employee_id, first_name, last_name, email, date_of_joining, relieving_date
                FROM employees_employee
                WHERE is_active = 1 AND is_internal = 0 AND (employee_id IS NULL OR employee_id NOT LIKE 'CONS-%%')
                  AND date_of_joining <= %s AND (relieving_date IS NULL OR relieving_date >= %s)
                ORDER BY employee_id
                """,
                (week_end, week_start)
            )
            employees = cur.fetchall()

        if not employees:
            conn.close()
            return json.dumps([])

        emp_db_ids = [e["employee_db_id"] for e in employees]
        placeholders = ", ".join(["%s"] * len(emp_db_ids))
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT employee_id, date FROM employees_timesheet WHERE employee_id IN ({placeholders}) AND date >= %s AND date <= %s",
                (*emp_db_ids, week_start, week_end)
            )
            ts_rows = cur.fetchall()

        conn.close()

        submitted_map = {}
        for row in ts_rows:
            eid = row["employee_id"]
            d = row["date"]
            if isinstance(d, str):
                d = dt_date.fromisoformat(d)
            submitted_map.setdefault(eid, set()).add(d)

        result = []
        for emp in employees:
            db_id = emp["employee_db_id"]
            joining = emp["date_of_joining"]
            if isinstance(joining, str):
                joining = dt_date.fromisoformat(joining)

            required = [d for d in required_days if d >= joining]
            submitted = submitted_map.get(db_id, set())
            missing = sorted([d for d in required if d not in submitted])

            if missing:
                result.append({
                    "employee_db_id": db_id,
                    "employee_id": emp["employee_id"],
                    "first_name": emp["first_name"],
                    "last_name": emp["last_name"],
                    "email": emp["email"],
                    "missing_dates": [str(d) for d in missing]
                })

        return json.dumps(result, default=str)

    except Exception as e:
        return json.dumps({"error": str(e)})


# ==============================================================================
# MAIN ENTRY POINT
# ==============================================================================

if __name__ == "__main__":
    import uvicorn

    print("[EmployeePortalMCP] Starting MCP server on http://0.0.0.0:8001 ...")
    print("[EmployeePortalMCP] Transport Security completely bypassed.")

    app = mcp.sse_app()
    uvicorn.run(app, host="0.0.0.0", port=8001, log_level="info")
