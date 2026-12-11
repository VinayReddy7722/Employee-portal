"""
Create May 2026 payslip for Duvvari Jhansi (MLOPS-18077) with PT=200
Based on the screenshot data - this is a relieving month payslip.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
import django
django.setup()

from decimal import Decimal
from employees.models import Payslip, Employee
from employees.salary_utils import get_month_proration_context, get_payroll_cycle_bounds

employee = Employee.objects.get(employee_id='MLOPS-18077')
print(f"Employee: {employee.full_name} (PK={employee.pk})")
print(f"Joining: {employee.date_of_joining}, Relieving: {employee.relieving_date}")

year = 2026
month = 5

# Check if already exists
existing = Payslip.objects.filter(employee=employee, month=month, year=year).first()
if existing:
    print(f"Payslip already exists! PK={existing.pk}")
    print("Deleting and recreating...")
    existing.delete()

# Full month CTC components (from screenshot)
full_basic = Decimal('13916.67')
full_hra = Decimal('8350.00')
full_travel = Decimal('2783.33')
full_medical = Decimal('0.00')
full_other = Decimal('2783.33')
arrears = Decimal('0.00')

full_gross = full_basic + full_hra + full_travel + full_medical + full_other
print(f"Full month gross: {full_gross}")

# Get proration context
ctx = get_month_proration_context(employee, year, month, relieving_date=employee.relieving_date)
days_in_month = ctx['days_in_month']
scope_days = ctx['scope_days']
print(f"Days in month: {days_in_month}, Scope days: {scope_days}")
print(f"Is partial: {ctx['is_partial_month']}, Is relieving: {ctx['is_relieving_month']}")

# Pro-rate factor
pro_rate_factor = Decimal(str(scope_days)) / Decimal(str(days_in_month))
print(f"Pro-rate factor: {pro_rate_factor}")

# Pro-rated components (stored in DB)
prorated_basic = full_basic * pro_rate_factor
prorated_hra = full_hra * pro_rate_factor
prorated_travel = full_travel * pro_rate_factor
prorated_medical = full_medical * pro_rate_factor
prorated_other = full_other * pro_rate_factor

prorated_gross = prorated_basic + prorated_hra + prorated_travel + prorated_medical + prorated_other
print(f"Pro-rated gross: {prorated_gross}")

# LWP and payroll days from screenshot
leaves = 12.5
payroll_days = 16.5

# Leave deduction: (full_gross / days_in_month) * leaves
leave_deduction = (full_gross / Decimal(str(days_in_month))) * Decimal(str(leaves))
print(f"Leave deduction: {leave_deduction}")

# Deductions from screenshot (with PT changed to 200)
pf = Decimal('888.87')
pt = Decimal('200.00')  # Changed from 0 to 200 as requested
esi = Decimal('0.00')
health_insurance = Decimal('0.00')
tds = Decimal('0.00')

total_deductions = pf + pt + esi + health_insurance + tds + leave_deduction
print(f"Total deductions: {total_deductions}")

# Net = full_gross + arrears - total_deductions (the model's save() will recalculate)
net = full_gross + arrears - total_deductions
print(f"Calculated net (before rounding): {net}")

# Create the payslip - the model's save() will recalculate net_salary automatically
payslip = Payslip(
    employee=employee,
    month=month,
    year=year,
    basic_salary=prorated_basic,
    hra=prorated_hra,
    travel_allowance=prorated_travel,
    medical=prorated_medical,
    other_allowances=prorated_other,
    arrears=arrears,
    full_basic=full_basic,
    full_hra=full_hra,
    full_travel=full_travel,
    full_medical=full_medical,
    full_other=full_other,
    pf=pf,
    pt=pt,
    esi=esi,
    health_insurance=health_insurance,
    tds=tds,
    deductions=leave_deduction,
    payroll_days=payroll_days,
    leaves=leaves,
    relieving_date=employee.relieving_date,
    net_salary=Decimal('0'),  # Will be recalculated by save()
)

payslip.save()
print(f"\nPayslip created successfully!")
print(f"PK: {payslip.pk}")
print(f"Slip Number: {payslip.slip_number}")
print(f"Net Salary (auto-calculated): {payslip.net_salary}")
print(f"PT: {payslip.pt}")
print(f"PF: {payslip.pf}")
print(f"Leave Deduction: {payslip.deductions}")
print(f"Total Deductions: {pf + pt + esi + health_insurance + tds + leave_deduction}")
