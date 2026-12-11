import os
import sys
import django

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet, Employee
from django.db.models import Q

# Identify internal employees (those who should have pending timesheets)
# Criteria: is_internal=True AND employee_id does not start with 'CONS-'
internal_employees = Employee.objects.filter(
    is_internal=True
).exclude(
    employee_id__startswith='CONS-'
)

print(f"Found {internal_employees.count()} internal employees.")

# Update their 'approved' timesheets back to 'pending'
# We only target those that were approved, likely by the recent command
count = Timesheet.objects.filter(
    employee__in=internal_employees,
    status='approved'
).update(status='pending')

print(f"Successfully moved {count} timesheet entries back to 'Pending' status.")
