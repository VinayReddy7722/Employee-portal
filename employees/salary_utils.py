from decimal import Decimal, ROUND_HALF_UP
from datetime import date as dt_date
import calendar




def to_decimal(value):
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def q2(value):
    return to_decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)




def get_payroll_cycle_bounds(year, month):
    y = int(year)
    m = int(month)
    start_date = dt_date(y, m, 1)
    end_date = dt_date(y, m, calendar.monthrange(y, m)[1])
    return start_date, end_date


def get_payroll_month(date_val):
    """
    Given a date, return the (year, month) of the calendar month it belongs to.
    """
    return date_val.year, date_val.month


def compute_insurance_monthly_share(premium_amount, premium_start_date, premium_end_date, includes_employer_pf=False):
    if not premium_amount:
        return Decimal("0.00")

    # Default to annual split when duration dates are incomplete.
    duration_months = 12
    if (
        premium_start_date
        and premium_end_date
        and premium_end_date >= premium_start_date
    ):
        # Use month difference as requested (end month - start month).
        duration_months = (
            (premium_end_date.year - premium_start_date.year) * 12
            + (premium_end_date.month - premium_start_date.month)
        )

    duration_months = max(1, int(duration_months))
    monthly_share = q2(to_decimal(premium_amount) / Decimal(str(duration_months)))
    
    if includes_employer_pf:
        monthly_share = monthly_share * Decimal("2")
        
    return monthly_share


def get_month_proration_context(employee, year, month, relieving_date=None):
    y = int(year)
    m = int(month)
    cycle_start, cycle_end = get_payroll_cycle_bounds(y, m)
    days_in_month = (cycle_end - cycle_start).days + 1

    joining_date = getattr(employee, "date_of_joining", None)
    emp_relieving = relieving_date or getattr(employee, "relieving_date", None)

    is_joining_month = bool(
        joining_date and cycle_start <= joining_date <= cycle_end
    )
    is_relieving_month = bool(
        emp_relieving and cycle_start <= emp_relieving <= cycle_end
    )

    scope_start = cycle_start
    scope_end = cycle_end

    if joining_date and joining_date > scope_start:
        scope_start = joining_date

    if emp_relieving and emp_relieving < scope_end:
        scope_end = emp_relieving

    scope_days = max(0, (scope_end - scope_start).days + 1)

    return {
        "days_in_month": days_in_month,
        "scope_days": max(0, int(scope_days)),
        "is_joining_month": is_joining_month,
        "is_relieving_month": is_relieving_month,
        "is_partial_month": bool(
            is_joining_month or is_relieving_month or int(scope_days) != int(days_in_month)
        ),
        "period_start": cycle_start,
        "period_end": cycle_end,
    }


def prorate_components(full_components, days_in_scope, days_in_month):
    if not days_in_month:
        return {k: Decimal("0.00") for k in full_components.keys()}

    factor = Decimal(str(days_in_scope)) / Decimal(str(days_in_month))
    return {k: q2(to_decimal(v) * factor) for k, v in full_components.items()}


def compute_payroll_days(scope_days, leaves):
    return max(0, float(scope_days) - float(leaves or 0))


def compute_leave_deduction(period_gross, days_in_scope, leaves):
    leaves = to_decimal(leaves)
    if leaves <= 0 or int(days_in_scope) <= 0:
        return Decimal("0.00")
    return q2((to_decimal(period_gross) / Decimal(str(days_in_scope))) * leaves)


def compute_pf_for_month(full_month_basic, payroll_days, days_in_month, is_consultant, includes_employer_pf=False, year=None, month=None):
    if is_consultant:
        return Decimal("0.00")

    if days_in_month <= 0:
        return Decimal("0.00")

    payroll_ratio = Decimal(str(payroll_days)) / Decimal(str(days_in_month))
    payroll_basic = to_decimal(full_month_basic) * payroll_ratio
    if year and month and int(year) == 2026 and int(month) == 9:
        p1_basic = payroll_basic * Decimal('16') / Decimal('30')
        p1_pf = min(p1_basic * Decimal('0.12'), Decimal('1800') * Decimal('16') / Decimal('30'))
        
        p2_basic = payroll_basic * Decimal('14') / Decimal('30')
        p2_pf = min(p2_basic * Decimal('0.12'), Decimal('3000') * Decimal('14') / Decimal('30'))
        
        pf_amount = q2(p1_pf + p2_pf)
    else:
        pf_amount = q2(payroll_basic * Decimal("0.12"))
        if year and month and (int(year) > 2026 or (int(year) == 2026 and int(month) > 9)):
            cap_amount = Decimal("3000.00")
        else:
            cap_amount = Decimal("1800.00")
            
        pf_amount = min(pf_amount, cap_amount)
    
    # If includes_employer_pf is True, double the PF (to include employer contribution)
    if includes_employer_pf:
        print(f"DEBUG: Doubling PF because includes_employer_pf is True")
        pf_amount = pf_amount * Decimal("2")
    
    print(f"DEBUG: Final PF Amount: {pf_amount}")
    return pf_amount


def compute_pt_for_month(pro_rated_gross, is_consultant):
    if is_consultant:
        return Decimal("0.00")

    period_gross = to_decimal(pro_rated_gross)
    if period_gross <= Decimal("15000"):
        return Decimal("0.00")

    return Decimal("200.00")


def compute_esi_for_month(full_month_gross, payroll_days, days_in_month, is_consultant, includes_employer_pf=False):
    if is_consultant:
        return Decimal("0.00")

    if days_in_month <= 0:
        return Decimal("0.00")

    gross = to_decimal(full_month_gross)
    payroll_ratio = Decimal(str(payroll_days)) / Decimal(str(days_in_month))
    period_gross = gross * payroll_ratio

    # ESIC eligibility remains threshold-based on both full and period gross.
    if gross >= Decimal("21000") or period_gross >= Decimal("21000"):
        return Decimal("0.00")

    esic_rate = Decimal("0.04") if includes_employer_pf else Decimal("0.0075")
    return q2(period_gross * esic_rate)


def compute_full_month_tds(monthly_gross, is_consultant, employee=None, year=None, month=None):
    gross = to_decimal(monthly_gross)
    if gross <= 0:
        return Decimal("0.00")

    if is_consultant:
        return q2(gross * Decimal("0.10"))

    from .tds_calculator import calculate_tds
    from datetime import date

    months_in_fy = 12
    if employee and year and month:
        joining_date = getattr(employee, "date_of_joining", None)
        if joining_date:
            y = int(year)
            m = int(month)
            # Find the financial year start (April 1st)
            fy_start_year = y if m >= 4 else y - 1
            fy_start_date = date(fy_start_year, 4, 1)

            # If joined within or after this FY start
            if joining_date >= fy_start_date:
                # Calculate months remaining in FY from joining month
                if joining_date.month >= 4:
                    months_in_fy = (12 - joining_date.month + 1) + 3
                else:
                    months_in_fy = 3 - joining_date.month + 1
            else:
                months_in_fy = 12

    annual_gross = float(gross) * months_in_fy
    tds_result = calculate_tds(annual_gross, month_count=months_in_fy)
    return q2(tds_result["Monthly TDS"].replace("₹", "").replace(",", ""))


def compute_tds_for_month(full_month_tds, payroll_days, days_in_month, is_partial_month):
    if not is_partial_month:
        return q2(full_month_tds)
    if days_in_month <= 0:
        return Decimal("0.00")
    ratio = Decimal(str(payroll_days)) / Decimal(str(days_in_month))
    return q2(to_decimal(full_month_tds) * ratio)
