import os
import sys
import django
from datetime import date

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet, TimesheetDocument, Employee

print("Checking weekly document links for Kavya in March...")

kavya = Employee.objects.filter(first_name__icontains='Kavya').first()
if not kavya:
    print("Kavya not found.")
    sys.exit(1)

kavya_ts = Timesheet.objects.filter(employee=kavya, date__month=3, date__year=2026).order_by('date')

for ts in kavya_ts:
    doc = ts.get_weekly_document
    doc_name = doc.file.name if doc else "NONE"
    print(f"{ts.date} ({ts.date.strftime('%a')}): {doc_name}")
