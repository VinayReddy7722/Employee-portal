import calendar
from datetime import date, timedelta
from .models import Holiday, LeaveBalance, LeaveApplication, Employee
from django.db.models import Q
from dateutil.relativedelta import relativedelta

def get_holidays_list(year=2026):
    """Returns a list of holiday dates for the given year (EXCLUDING optional holidays)."""
    return list(Holiday.objects.filter(date__year=year, is_optional=False).values_list('date', flat=True))

def is_holiday_or_weekend(dt):
    """Checks if a date is a holiday or a weekend (EXCLUDING optional holidays)."""
    if dt.weekday() >= 5:  # Saturday or Sunday
        return True
    return Holiday.objects.filter(date=dt, is_optional=False).exists()

def get_holiday_dates(year):
    """Returns a set of non-optional holiday dates for the given year."""
    return set(Holiday.objects.filter(date__year=year, is_optional=False).values_list('date', flat=True))

INTERNAL_COMPANY_FILTER = 'internal'


def apply_leave_company_filter(queryset, company_filter):
    """Filter leave applications by company assignment or internal employees."""
    if not company_filter:
        return queryset
    if str(company_filter).lower() == INTERNAL_COMPANY_FILTER:
        return queryset.filter(employee__is_internal=True)
    return queryset.filter(
        employee__employeeproject__project__company_id=company_filter
    ).distinct()


def filter_leaves_overlapping_date_range(queryset, from_date=None, to_date=None):
    """
    Return leaves that overlap the given date range (inclusive).
    A leave from Apr 24 to May 10 matches both April-only and May-only filters.
    """
    if from_date:
        queryset = queryset.filter(end_date__gte=from_date)
    if to_date:
        queryset = queryset.filter(start_date__lte=to_date)
    return queryset


def calculate_accrued_leaves(employee, as_of_date=None):
    """
    Calculates leaves accrued for an employee.
    Rule:
    1. During probation, monthly leaves (1 leave per month) do NOT carry forward.
       If an employee is on probation as of the date, their accrued balance is 1.0
       (for current month only, non-cumulative).
    2. Leaves accrued during the probation period do NOT carry forward after probation completes.
       Confirmed leave accumulation begins from the month probation ends.
    3. If probation_period_months == 0 (no probation), leaves accrue 1 per month from date_of_joining and carry forward normally.
    """
    if as_of_date is None:
        as_of_date = date.today()
    
    doj = getattr(employee, 'date_of_joining', None)
    if not doj:
        return 0.0

    if as_of_date < doj:
        return 0.0

    prob_period = getattr(employee, 'probation_period_months', 3)
    prob_end = getattr(employee, 'effective_probation_end_date', None)

    # If no probation (probation waived or 0 months)
    if prob_period == 0 or not prob_end:
        if doj.year == as_of_date.year:
            return float(max(0, as_of_date.month - doj.month + 1))
        elif doj.year < as_of_date.year:
            return float(as_of_date.month)
        else:
            return 0.0

    # Employee has probation:
    # Case A: As of this date, employee is STILL on probation
    if as_of_date < prob_end:
        # During probation, leaves earned in previous months do NOT carry forward.
        # Exactly 1.0 leave is available for the current active month.
        if as_of_date.year == doj.year and as_of_date.month < doj.month:
            return 0.0
        return 1.0

    # Case B: As of this date, employee has COMPLETED probation
    # Probation leaves do NOT carry forward into confirmed leave balance.
    # Confirmed leaves accumulate starting from the probation end month.
    if prob_end.year == as_of_date.year:
        prob_end_month = prob_end.month
        if as_of_date.month >= prob_end_month:
            return float(as_of_date.month - prob_end_month + 1)
        else:
            return 0.0
    elif prob_end.year < as_of_date.year:
        # Probation ended in a prior year -> full monthly accrual in the current year
        return float(as_of_date.month)
    else:
        return 0.0

def check_sandwich_leave(employee, start_date, end_date):
    """
    Checks if the leave application violates the sandwich rule.
    Rule: TRUE SANDWICH LEAVE (leave on BOTH sides of weekend/holiday) is limited to 2 per year.
    Bridge leaves (one side only) have NO limitations.
    Once sandwich limit is exceeded, weekends/holidays in between are considered leave.
    Detects both internal sandwiches and split sandwiches (separate applications bridging a weekend).
    """
    # 1. Check if this is an INTERNAL SANDWICH (has non-working days INSIDE the leave period)
    # A sandwich means: Working day leave → Weekend/Holiday → Working day leave
    
    has_internal_non_working = False
    has_working_before_gap = False
    has_working_after_gap = False
    
    curr = start_date
    while curr <= end_date:
        if is_holiday_or_weekend(curr):
            has_internal_non_working = True
            # Check if there are working days before this gap
            check = start_date
            while check < curr:
                if not is_holiday_or_weekend(check):
                    has_working_before_gap = True
                    break
                check += timedelta(days=1)
            # Check if there are working days after this gap
            check = curr + timedelta(days=1)
            while check <= end_date:
                if not is_holiday_or_weekend(check):
                    has_working_after_gap = True
                    break
                check += timedelta(days=1)
            break
        curr += timedelta(days=1)
    
    is_internal_sandwich = has_internal_non_working and has_working_before_gap and has_working_after_gap
    
    # 2. Check if this is a SPLIT SANDWICH (separate application on other side of weekend)
    is_split, _, _, _ = is_split_sandwich(employee, start_date, end_date)
    
    is_true_sandwich = is_internal_sandwich or is_split
    
    if not is_true_sandwich:
        return False, 0, ""
        
    # 3. Count how many TRUE SANDWICH leaves were already used THIS PERIOD
    year = start_date.year
    month = start_date.month
    
    # Determine Period
    if 1 <= month <= 6:
        period_start = date(year, 1, 1)
        period_end = date(year, 6, 30)
        period_name = "Jan-Jun"
    else:
        period_start = date(year, 7, 1)
        period_end = date(year, 12, 31)
        period_name = "Jul-Dec"
    
    approved_apps = LeaveApplication.objects.filter(
        employee=employee,
        status='approved',
        start_date__gte=period_start,
        start_date__lte=period_end
    ).order_by('start_date')
    
    sandwich_count = 0
    for app in approved_apps:
        # Check if approved app was a sandwich (internal or split)
        if app.is_sandwich_leave:
            sandwich_count += 1
            
    # Limit is 1 per 6-month period (Total 2 per year)
    if sandwich_count >= 1: 
        return True, sandwich_count, period_name
    
    return False, sandwich_count, period_name

def get_sandwich_days(start_date, end_date):
    """Calculates all days in the range including weekends and holidays."""
    days = (end_date - start_date).days + 1
    return float(days)


def collect_bridge_gap_days(earlier_boundary, later_boundary):
    """
    Return non-working days strictly between two leave boundaries (exclusive).
    earlier_boundary: end date of the earlier leave.
    later_boundary: start date of the later leave.
    Returns None if any working day sits in the gap or if there is no weekend/holiday gap.
    """
    if not earlier_boundary or not later_boundary:
        return None
    if later_boundary <= earlier_boundary + timedelta(days=1):
        return None

    gap_dates = []
    curr = earlier_boundary + timedelta(days=1)
    while curr < later_boundary:
        if not is_holiday_or_weekend(curr):
            return None
        gap_dates.append(curr)
        curr += timedelta(days=1)

    return gap_dates or None


def is_split_sandwich(employee, start_date, end_date, current_leave=None):
    """
    Checks if there's a leave (approved or pending) on either side of the requested range,
    separated only by weekends or holidays (bridge days).
    Every calendar day between the two leaves must be non-working (no working days in the gap).
    Only considers other leaves that were applied BEFORE the current leave (smaller ID).
    Returns (is_split, bridge_days_count, side, bridge_dates)
    """
    active_statuses = ['approved', 'pending', 'cancel_requested']

    def _other_leaves_query(**filters):
        qs = LeaveApplication.objects.filter(
            employee=employee,
            status__in=active_statuses,
            **filters,
        )
        if current_leave and current_leave.id:
            qs = qs.filter(id__lt=current_leave.id)
        return qs

    # 1. Earlier leave ends, then only weekend/holiday days, then this leave starts
    prev_leaves = _other_leaves_query(end_date__lt=start_date).order_by('-end_date')
    for prev in prev_leaves:
        gap_dates = collect_bridge_gap_days(prev.end_date, start_date)
        if gap_dates is not None:
            return True, len(gap_dates), 'before', gap_dates

    # 2. This leave ends, then only weekend/holiday days, then a later leave starts
    next_leaves = _other_leaves_query(start_date__gt=end_date).order_by('start_date')
    for nxt in next_leaves:
        gap_dates = collect_bridge_gap_days(end_date, nxt.start_date)
        if gap_dates is not None:
            return True, len(gap_dates), 'after', gap_dates

    return False, 0, None, []

