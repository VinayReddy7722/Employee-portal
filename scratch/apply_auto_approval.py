import os
import sys
import django

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet, Employee
from django.db.models import Q

# Identify Contractors/Consultants
# Rule: is_internal=False OR employee_id starts with 'CONS-'
contractors = Employee.objects.filter(
    Q(is_internal=False) | Q(employee_id__startswith='CONS-')
)

print(f"Found {contractors.count()} contractor/consultant employees.")

# Auto-approve their timesheets
count = Timesheet.objects.filter(
    employee__in=contractors
).update(status='approved')

print(f"Successfully auto-approved {count} contractor timesheet entries.")

# Verify Internal Employees are still pending
internal_employees = Employee.objects.filter(
    is_internal=True
).exclude(
    employee_id__startswith='CONS-'
)
pending_count = Timesheet.objects.filter(
    employee__in=internal_employees,
    status='pending'
).count()

print(f"Internal employees' pending timesheets remaining: {pending_count}")
