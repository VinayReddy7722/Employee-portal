import os
import sys
import django
from datetime import date

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet, TimesheetDocument, Employee

print("Checking weekly document links for Jhansi in March...")

jhansi = Employee.objects.filter(first_name__icontains='Jhansi').first()
if not jhansi:
    print("Jhansi not found.")
    sys.exit(1)

jhansi_ts = Timesheet.objects.filter(employee=jhansi, date__month=3, date__year=2026).order_by('date')

for ts in jhansi_ts:
    doc = ts.get_weekly_document
    doc_name = doc.file.name if doc else "NONE"
    print(f"{ts.date} ({ts.date.strftime('%a')}): {doc_name}")
